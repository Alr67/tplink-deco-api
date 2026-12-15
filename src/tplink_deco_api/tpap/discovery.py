"""TDP discovery: ask a Deco over UDP which TPAP port and login options it offers."""

from __future__ import annotations

import hashlib
import logging
import os
import socket
import struct
import zlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .._json import JsonObject, get_bool, get_int, get_int_tuple, get_object, get_str, loads
from ..exceptions import TransportError

if TYPE_CHECKING:
    from collections.abc import Callable

log: logging.Logger = logging.getLogger("tplink_deco_api.tpap")

TDP_PORT: int = 20002
DEFAULT_TPAP_PORT: int = 30001
# The TDP checksum slot is seeded with this constant before hashing.
CRC_PLACEHOLDER: int = 0x5A6B7C8D

_HEADER = struct.Struct(">BBHHBBII")
_VERSION = 2
_OPCODE_DISCOVERY = 1
_FLAG_REQUEST = 0x11
_MAX_DATAGRAM = 65535

type DatagramExchange = Callable[[bytes, str, int, float], bytes]


@dataclass(frozen=True)
class TdpInfo:
    """What a Deco advertises about its TPAP service in the TDP discovery reply."""

    port: int = DEFAULT_TPAP_PORT
    tls: int = 0
    pake: tuple[int, ...] = ()
    user_hash_type: int = 1
    noc: bool = False
    dac: bool = False
    owner: str = ""
    mac: str = ""
    model: str = ""
    role: str = ""

    @classmethod
    def from_api(cls, data: JsonObject) -> TdpInfo:
        """Build ``TdpInfo`` from the reply's ``result`` object (or the bare object)."""
        result = get_object(data, "result") or data
        tpap = get_object(result, "tpap")
        return cls(
            port=get_int(tpap, "port", DEFAULT_TPAP_PORT),
            tls=get_int(tpap, "tls"),
            pake=get_int_tuple(tpap, "pake"),
            user_hash_type=get_int(tpap, "user_hash_type", 1),
            noc=get_bool(tpap, "noc"),
            dac=get_bool(tpap, "dac"),
            owner=get_str(result, "owner"),
            mac=get_str(result, "mac"),
            model=get_str(result, "device_model"),
            role=get_str(result, "role"),
        )

    def is_owned_by(self, email: str) -> bool:
        """Return ``True`` when ``owner`` is the MD5 of ``email`` (the bound TP-Link ID)."""
        digest = hashlib.md5(email.encode(), usedforsecurity=False).hexdigest()
        return digest == self.owner.lower()


def build_discovery_packet(serial: int) -> bytes:
    """Return a TDP v2 discovery request with an empty payload and a valid checksum."""
    head = _HEADER.pack(
        _VERSION, 0, _OPCODE_DISCOVERY, 0, _FLAG_REQUEST, 0, serial, CRC_PLACEHOLDER
    )
    crc = zlib.crc32(head) & 0xFFFFFFFF
    return head[:-4] + struct.pack(">I", crc)


def parse_discovery_reply(datagram: bytes) -> TdpInfo:
    """Parse a TDP reply datagram into :class:`TdpInfo`."""
    if len(datagram) < _HEADER.size:
        message = f"Failed to parse TDP reply: only {len(datagram)} bytes"
        raise TransportError(message)
    length = _HEADER.unpack(datagram[: _HEADER.size])[3]
    body = datagram[_HEADER.size : _HEADER.size + length]
    try:
        return TdpInfo.from_api(loads(body))
    except ValueError as exc:
        message = "Failed to parse TDP reply: payload is not a JSON object"
        raise TransportError(message) from exc


def discover(
    host: str,
    *,
    timeout: float = 3.0,
    exchange: DatagramExchange | None = None,
) -> TdpInfo:
    """Send one TDP discovery request to ``host`` and return what it advertises."""
    serial = int.from_bytes(os.urandom(4), "big") & 0x0FFFFFFF
    send = exchange or _udp_exchange
    log.debug("Sending TDP discovery to %s:%d", host, TDP_PORT)
    info = parse_discovery_reply(send(build_discovery_packet(serial), host, TDP_PORT, timeout))
    log.debug(
        "TDP reply: model=%s port=%d hash_type=%d", info.model, info.port, info.user_hash_type
    )
    return info


def _udp_exchange(packet: bytes, host: str, port: int, timeout: float) -> bytes:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(packet, (host, port))
            data, _addr = sock.recvfrom(_MAX_DATAGRAM)
    except OSError as exc:
        message = f"Failed to discover {host}: {exc!r}"
        raise TransportError(message) from exc
    return data
