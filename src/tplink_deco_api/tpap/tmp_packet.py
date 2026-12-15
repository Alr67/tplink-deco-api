"""TMP v1 packets carried inside the decrypted TSLP business payload."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from ..exceptions import TransportError

# The TMP header CRC slot is seeded with this constant before hashing.
CRC_PLACEHOLDER: int = 0x5A6B7C8D
HEADER_SIZE: int = 16
TYPE_DATA: int = 5

_HEADER = struct.Struct(">BBBBHBBII")
_VERSION = 1
_SUBVERSION = 1
_MIN_CONTROL_SIZE = 3


@dataclass(frozen=True)
class TmpPacket:
    """A TMP v1 packet; control packets are 4 bytes long and carry no payload or sequence."""

    packet_type: int
    payload: bytes = b""
    seq: int = 0
    error_code: int = 0
    flag: int = 0
    is_control: bool = False

    def encode(self) -> bytes:
        """Serialise the packet, filling in the CRC over header and payload."""
        if self.is_control:
            return bytes([_VERSION, _SUBVERSION, self.packet_type, 0])
        head = _HEADER.pack(
            _VERSION,
            _SUBVERSION,
            self.packet_type,
            self.error_code,
            len(self.payload),
            self.flag,
            0,
            self.seq,
            CRC_PLACEHOLDER,
        )
        crc = zlib.crc32(head + self.payload) & 0xFFFFFFFF
        return head[:-4] + struct.pack(">I", crc) + self.payload

    @classmethod
    def decode(cls, raw: bytes) -> TmpPacket:
        """Parse a TMP packet; anything shorter than a full header is a control packet."""
        if len(raw) < HEADER_SIZE:
            if len(raw) < _MIN_CONTROL_SIZE:
                message = f"Failed to decode TMP packet: only {len(raw)} bytes"
                raise TransportError(message)
            return cls(packet_type=raw[2], is_control=True)
        _v, _s, packet_type, error_code, length, flag, _r, seq, _crc = _HEADER.unpack(
            raw[:HEADER_SIZE]
        )
        payload = raw[HEADER_SIZE : HEADER_SIZE + length]
        if len(payload) != length:
            message = f"Failed to decode TMP packet: expected {length} bytes, got {len(payload)}"
            raise TransportError(message)
        return cls(
            packet_type=packet_type,
            payload=payload,
            seq=seq,
            error_code=error_code,
            flag=flag,
        )
