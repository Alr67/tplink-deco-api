"""High-level TPAP client: the transport the Deco app uses for settings luci does not expose."""

from __future__ import annotations

import gzip
import json
import logging
import zlib
from typing import TYPE_CHECKING, Self

from .._json import JsonObject, get_int, get_object, loads
from ..exceptions import ApiError, AuthenticationError, DecoError, TransportError
from ..services.app_client_service import AppClientService
from ..services.app_wireless_service import AppWirelessService
from ..services.channel_service import ChannelService
from .appv2_packet import (
    CHUNK_SIZE,
    TYPE_DATA_PULL_ACK,
    TYPE_DATA_PUSH_ACK,
    AppV2Packet,
)
from .byte_stream import open_tls_stream
from .discovery import DEFAULT_TPAP_PORT, TdpInfo, discover
from .session import USER_HASH_SHA256, TpapSession
from .tmp_packet import TYPE_DATA, TmpPacket

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from types import TracebackType

    from .._json import JsonValue
    from .byte_stream import StreamConnector

log: logging.Logger = logging.getLogger("tplink_deco_api.tpap")

OPCODE_TOKEN_ALLOC: int = 1
OPCODE_TOKEN_VERIFY: int = 2
OPCODE_TOKEN_FREE: int = 3
_MAX_SKIPPED_PACKETS = 16
_TXN_MASK = 0x7FFF


class TpapClient:
    """Logs in to the router's TPAP service (port 30001) and sends AppV2 requests.

    ``email`` is the TP-Link ID that owns the network and ``password`` its
    password, which is also the luci admin password. Unless ``verify_owner`` is
    turned off, :meth:`login` first runs TDP discovery and refuses to try a
    password when the device is not bound to ``email``: failed SPAKE2+
    attempts count towards a device-side lockout.
    """

    def __init__(  # noqa: PLR0913 - connection knobs plus two test seams
        self,
        host: str,
        email: str,
        password: str,
        *,
        port: int | None = None,
        timeout: float = 15.0,
        verify_owner: bool = True,
        connector: StreamConnector = open_tls_stream,
        discoverer: Callable[[str], TdpInfo] | None = None,
    ) -> None:
        if not email or not password:
            message = "Failed to create TPAP client: email and password are required"
            raise ValueError(message)
        self._host = host
        self._email = email
        self._password = password
        self._port = port
        self._timeout = timeout
        self._verify_owner = verify_owner
        self._connector = connector
        self._discoverer = discoverer or (lambda target: discover(target, timeout=timeout))
        self._session: TpapSession | None = None
        self._token: bytes = b""
        self._tdp_info: TdpInfo | None = None
        self._tmp_seq = 0
        self._txn_id = 0
        self._channels = ChannelService(self.request)
        self._wireless = AppWirelessService(self.request)
        self._clients = AppClientService(self.request)

    def __repr__(self) -> str:
        return f"TpapClient(host={self._host!r}, authenticated={self.is_authenticated()})"

    @property
    def channels(self) -> ChannelService:
        """Read and change per-band Wi-Fi channel and channel width."""
        return self._channels

    @property
    def clients(self) -> AppClientService:
        """List clients and nodes and pin a client to a node or band (link priority)."""
        return self._clients

    @property
    def wireless(self) -> AppWirelessService:
        """Read the Wi-Fi networks per band and turn the IoT network on or off."""
        return self._wireless

    @property
    def tdp_info(self) -> TdpInfo | None:
        """Return what TDP discovery reported, or ``None`` when it was skipped."""
        return self._tdp_info

    def __enter__(self) -> Self:
        self.login()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def is_authenticated(self) -> bool:
        """Return ``True`` while a logged-in TPAP session is open."""
        return self._session is not None and self._session.is_authenticated

    def login(self) -> None:
        """Discover, connect, run the SPAKE2+ login and open an AppV2 session token."""
        self.close()
        port, user_hash_type = self._resolve_endpoint()
        session = TpapSession(self._connector(self._host, port, self._timeout))
        try:
            session.login(self._email, self._password, user_hash_type=user_hash_type)
        except BaseException:
            session.close()
            raise
        self._session = session
        self._tmp_seq = 0
        self._txn_id = 0
        try:
            token = self.request_raw(OPCODE_TOKEN_ALLOC)
            self.request_raw(OPCODE_TOKEN_VERIFY, token)
        except BaseException:
            self.close()
            raise
        self._token = token
        log.info("TPAP session open on %s:%d", self._host, port)

    def close(self) -> None:
        """Free the AppV2 token and close the connection; safe to call twice."""
        session = self._session
        if session is None:
            return
        if self._token:
            try:
                self.request_raw(OPCODE_TOKEN_FREE, self._token)
            except DecoError:
                log.debug("Ignoring failure to free the TPAP token on close")
        self._token = b""
        self._session = None
        session.close()

    def request(self, opcode: int, payload: Mapping[str, JsonValue] | None = None) -> JsonObject:
        """Send ``payload`` as JSON to ``opcode`` and return the reply's ``result`` object.

        A non-zero ``error_code`` in the reply raises :class:`~tplink_deco_api.ApiError`.
        """
        body = b"" if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        raw = self.request_raw(opcode, body)
        if not raw:
            return {}
        try:
            parsed = loads(raw)
        except ValueError as exc:
            message = f"Failed to parse reply to opcode {opcode:#06x}: not a JSON object"
            raise TransportError(message) from exc
        error_code = get_int(parsed, "error_code")
        if error_code != 0:
            raise ApiError(error_code)
        return get_object(parsed, "result")

    def request_raw(self, opcode: int, payload: bytes = b"") -> bytes:
        """Run one AppV2 transaction and return the reply data, reassembled and inflated."""
        self._txn_id = (self._txn_id + 1) & _TXN_MASK
        txn_id = self._txn_id
        log.debug("AppV2 request opcode=%#06x txn=%d (%d bytes)", opcode, txn_id, len(payload))
        reply = AppV2Packet(opcode=opcode, packet_type=0, txn_id=txn_id)
        for chunk in AppV2Packet.push_chunks(opcode, txn_id, payload):
            reply = self._exchange(chunk)
        if reply.base_type == TYPE_DATA_PUSH_ACK:
            reply = self._exchange(AppV2Packet.pull(opcode, txn_id, 0))
        if reply.base_type != TYPE_DATA_PULL_ACK:
            message = (
                f"Failed to read reply to opcode {opcode:#06x}: packet type {reply.packet_type}"
            )
            raise TransportError(message)
        data = self._collect(reply)
        log.debug("AppV2 reply opcode=%#06x txn=%d (%d bytes)", opcode, txn_id, len(data))
        return data

    def _collect(self, first: AppV2Packet) -> bytes:
        data = bytearray(first.payload)
        total = first.total_length
        while len(data) < total:
            offset = len(data)
            if offset % CHUNK_SIZE:
                message = f"Failed to reassemble reply: chunk ended at unaligned offset {offset}"
                raise TransportError(message)
            part = self._exchange(AppV2Packet.pull(first.opcode, first.txn_id, offset))
            if part.base_type != TYPE_DATA_PULL_ACK or part.offset != offset or not part.payload:
                message = f"Failed to reassemble reply: bad chunk at offset {offset}"
                raise TransportError(message)
            data += part.payload
        if len(data) != total:
            message = f"Failed to reassemble reply: got {len(data)} of {total} bytes"
            raise TransportError(message)
        if data and zlib.crc32(data) & 0xFFFFFFFF != first.crc:
            message = "Failed to reassemble reply: CRC32 mismatch"
            raise TransportError(message)
        if first.is_compressed and data:
            try:
                return gzip.decompress(bytes(data))
            except (OSError, EOFError) as exc:
                message = "Failed to inflate reply: invalid gzip data"
                raise TransportError(message) from exc
        return bytes(data)

    def _exchange(self, packet: AppV2Packet) -> AppV2Packet:
        session = self._require_session()
        self._tmp_seq += 1
        tmp = TmpPacket(packet_type=TYPE_DATA, payload=packet.encode(), seq=self._tmp_seq)
        session.send_business(tmp.encode())
        for _ in range(_MAX_SKIPPED_PACKETS):
            reply_tmp = TmpPacket.decode(session.recv_business())
            if reply_tmp.is_control or reply_tmp.packet_type != TYPE_DATA:
                log.debug("Skipping TMP packet type %d", reply_tmp.packet_type)
                continue
            if reply_tmp.error_code != 0:
                raise ApiError(reply_tmp.error_code)
            reply = AppV2Packet.decode(reply_tmp.payload)
            if reply.txn_id == packet.txn_id and reply.opcode == packet.opcode:
                return reply
            log.debug("Skipping AppV2 packet for txn %d opcode %#06x", reply.txn_id, reply.opcode)
        message = f"Failed to read reply to opcode {packet.opcode:#06x}: no matching packet"
        raise TransportError(message)

    def _resolve_endpoint(self) -> tuple[int, int]:
        if self._port is not None and not self._verify_owner:
            return self._port, USER_HASH_SHA256
        info = self._discoverer(self._host)
        self._tdp_info = info
        if self._verify_owner and not info.is_owned_by(self._email):
            message = (
                "Failed to login: the device is not bound to this TP-Link ID "
                "(TDP owner hash differs); not sending the password"
            )
            raise AuthenticationError(message)
        return (self._port or info.port or DEFAULT_TPAP_PORT), info.user_hash_type

    def _require_session(self) -> TpapSession:
        if self._session is None:
            message = "Failed to send TPAP request: not authenticated, call login() first"
            raise AuthenticationError(message)
        return self._session
