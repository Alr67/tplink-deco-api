"""In-memory Deco that speaks TPAP: the verifier side of SPAKE2+ plus AppV2 replies.

Frames the client sends are parsed and answered immediately, so the session
code runs against byte-exact replies generated in the test without a socket.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import json
import struct
import zlib
from collections.abc import Callable
from typing import TYPE_CHECKING

from tplink_deco_api.tpap import _p256
from tplink_deco_api.tpap.appv2_packet import (
    CHUNK_SIZE,
    FLAG_COMPRESSED,
    TYPE_DATA_PULL,
    TYPE_DATA_PULL_ACK,
    TYPE_DATA_PUSH_ACK,
    AppV2Packet,
)
from tplink_deco_api.tpap.session_cipher import SessionCipher
from tplink_deco_api.tpap.spake2p import _M, _N, derive_w0_w1, hkdf_sha256
from tplink_deco_api.tpap.tmp_packet import TmpPacket
from tplink_deco_api.tpap.tslp_frame import (
    DIRECTION_REPLY,
    HEADER_SIZE,
    TYPE_AUTH,
    TYPE_BUSINESS,
    TslpFrame,
)

if TYPE_CHECKING:
    from tplink_deco_api._json import JsonValue

type Handler = Callable[[bytes], bytes]

TOKEN = b"0123456789abcdef0123456789abcdef"
ITERATIONS = 1000


class FakeDevice:
    """A ByteStream that plays the router; ``handlers`` map opcodes to reply data."""

    def __init__(  # noqa: PLR0913 - test knobs
        self,
        email: str,
        password: str,
        *,
        start_seq: int | None = None,
        register_extra: dict[str, JsonValue] | None = None,
        register_error: int = 0,
        share_error: int = 0,
        compress: bool = False,
        push_ack_last: bool = False,
        control_before_reply: bool = False,
    ) -> None:
        self.email = email
        self.password = password
        self.start_seq = start_seq
        self.register_extra = register_extra or {}
        self.register_error = register_error
        self.share_error = share_error
        self.compress = compress
        self.push_ack_last = push_ack_last
        self.control_before_reply = control_before_reply
        self.handlers: dict[int, Handler] = {
            1: lambda _payload: TOKEN,
            2: lambda _payload: b"",
            3: lambda _payload: b"",
        }
        self.requests: list[tuple[int, bytes]] = []
        self.business_seqs: list[int] = []
        self.auth_requests: list[dict[str, JsonValue]] = []
        self.closed = False
        self._out = bytearray()
        self._in = bytearray()
        self._cipher: SessionCipher | None = None
        self._pending: dict[int, bytearray] = {}
        self._replies: dict[int, bytes] = {}
        self._reply_seq = 1000
        self._y = 0x1234567890ABCDEF
        self._w0 = 0
        self._l_point: _p256.Point = None
        self._y_point: _p256.Point = None
        self._context = b""

    def sendall(self, data: bytes, /) -> None:
        self._in += data
        while len(self._in) >= HEADER_SIZE:
            length = TslpFrame.payload_length(bytes(self._in[:HEADER_SIZE]))
            if len(self._in) < HEADER_SIZE + length:
                return
            frame = TslpFrame.decode(
                bytes(self._in[:HEADER_SIZE]), bytes(self._in[HEADER_SIZE : HEADER_SIZE + length])
            )
            del self._in[: HEADER_SIZE + length]
            self._handle(frame)

    def recv(self, size: int, /) -> bytes:
        chunk = bytes(self._out[: min(size, 7)])
        del self._out[: len(chunk)]
        return chunk

    def close(self) -> None:
        self.closed = True

    def _handle(self, frame: TslpFrame) -> None:
        if frame.packet_type == TYPE_AUTH:
            self._handle_auth(json.loads(frame.payload))
            return
        assert self._cipher is not None
        self.business_seqs.append(frame.seq)
        tmp = TmpPacket.decode(self._cipher.decrypt(frame.seq, frame.payload))
        self._handle_appv2(AppV2Packet.decode(tmp.payload))

    def _handle_auth(self, request: dict[str, dict[str, JsonValue]]) -> None:
        params = request["params"]
        self.auth_requests.append(params)
        if params["sub_method"] == "pake_register":
            self._reply_auth(self._register(params))
        else:
            self._reply_auth(self._share(params))

    def _register(self, params: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if self.register_error:
            return {"error_code": self.register_error}
        salt = b"s" * 16
        dev_random = b"d" * 32
        user_random = base64.b64decode(str(params["user_random"]))
        passcode = f"{self.email}/{self.password}".encode()
        self._w0, w1 = derive_w0_w1(passcode, salt, ITERATIONS)
        self._l_point = _p256.multiply(w1, _p256.G)
        self._y_point = _p256.add(_p256.multiply(self._y, _p256.G), _p256.multiply(self._w0, _N))
        self._context = hashlib.sha256(b"PAKE V1" + user_random + dev_random).digest()
        return {
            "error_code": 0,
            "result": {
                "dev_random": _b64(dev_random),
                "dev_salt": _b64(salt),
                "dev_share": _b64(_p256.encode(self._y_point)),
                "iterations": ITERATIONS,
                "cipher_suites": 1,
                "encryption": "aes_128_ccm",
                **self.register_extra,
            },
        }

    def _share(self, params: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if self.share_error:
            return {"error_code": self.share_error}
        x_point = _p256.decode(base64.b64decode(str(params["user_share"])))
        unmasked = _p256.add(x_point, _p256.negate(_p256.multiply(self._w0, _M)))
        z_point = _p256.multiply(self._y, unmasked)
        v_point = _p256.multiply(self._y, self._l_point)
        x_bytes, y_bytes = _p256.encode(x_point), _p256.encode(self._y_point)
        items = (
            self._context,
            b"",
            b"",
            _p256.encode(_M),
            _p256.encode(_N),
            x_bytes,
            y_bytes,
            _p256.encode(z_point),
            _p256.encode(v_point),
            self._w0.to_bytes(32, "big"),
        )
        k_main = hashlib.sha256(b"".join(struct.pack("<Q", len(i)) + i for i in items)).digest()
        conf = hkdf_sha256(k_main, b"ConfirmationKeys", 64)
        expected = hmac.new(conf[:32], y_bytes, hashlib.sha256).digest()
        if base64.b64decode(str(params["user_confirm"])) != expected:
            return {"error_code": -40401}
        self._cipher = SessionCipher.from_shared_key(hkdf_sha256(k_main, b"SharedKey", 32))
        result: dict[str, JsonValue] = {
            "stok": "stok-value",
            "expired": 3600,
            "dev_confirm": _b64(hmac.new(conf[32:], x_bytes, hashlib.sha256).digest()),
        }
        if self.start_seq is not None:
            result["start_seq"] = self.start_seq
        return {"error_code": 0, "result": result}

    def _reply_auth(self, body: dict[str, JsonValue]) -> None:
        frame = TslpFrame(
            packet_type=TYPE_AUTH,
            payload=json.dumps(body).encode(),
            seq=7,
            direction=DIRECTION_REPLY,
        )
        self._out += frame.encode()

    def _handle_appv2(self, packet: AppV2Packet) -> None:
        if packet.base_type == TYPE_DATA_PULL:
            self._send_chunk(packet, self._replies[packet.txn_id], packet.offset)
            return
        buffer = self._pending.setdefault(packet.txn_id, bytearray())
        buffer += packet.payload
        if packet.total_length and len(buffer) < packet.total_length:
            self._send_appv2(
                AppV2Packet(
                    opcode=packet.opcode, packet_type=TYPE_DATA_PUSH_ACK, txn_id=packet.txn_id
                )
            )
            return
        request = bytes(self._pending.pop(packet.txn_id))
        self.requests.append((packet.opcode, request))
        data = self.handlers[packet.opcode](request)
        if self.compress and data:
            data = gzip.compress(data)
        self._replies[packet.txn_id] = data
        if self.push_ack_last:
            self._send_appv2(
                AppV2Packet(
                    opcode=packet.opcode, packet_type=TYPE_DATA_PUSH_ACK, txn_id=packet.txn_id
                )
            )
            return
        self._send_chunk(packet, data, 0)

    def _send_chunk(self, request: AppV2Packet, data: bytes, offset: int) -> None:
        packet_type = TYPE_DATA_PULL_ACK | (FLAG_COMPRESSED if self.compress else 0)
        self._send_appv2(
            AppV2Packet(
                opcode=request.opcode,
                packet_type=packet_type,
                txn_id=request.txn_id,
                payload=data[offset : offset + CHUNK_SIZE],
                crc=zlib.crc32(data) & 0xFFFFFFFF if data else 0,
                total_length=len(data),
                offset=offset,
            )
        )

    def _send_appv2(self, packet: AppV2Packet) -> None:
        assert self._cipher is not None
        if self.control_before_reply:
            self._send_tmp(TmpPacket(packet_type=2, is_control=True).encode())
            other = AppV2Packet(opcode=0x9999, packet_type=TYPE_DATA_PULL_ACK, txn_id=0x7FFF)
            self._send_tmp(TmpPacket(packet_type=5, payload=other.encode(), seq=1).encode())
        self._send_tmp(TmpPacket(packet_type=5, payload=packet.encode(), seq=1).encode())

    def _send_tmp(self, plaintext: bytes) -> None:
        assert self._cipher is not None
        self._reply_seq += 1
        frame = TslpFrame(
            packet_type=TYPE_BUSINESS,
            payload=self._cipher.encrypt(self._reply_seq, plaintext),
            seq=self._reply_seq,
            channel=b"TMP",
            direction=DIRECTION_REPLY,
        )
        self._out += frame.encode()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()
