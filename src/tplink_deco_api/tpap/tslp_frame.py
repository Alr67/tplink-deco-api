"""TSLP framing: the 24-byte envelope around every TPAP message on the TLS stream."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from ..exceptions import TransportError

# The app seeds the CRC slot with this constant (Java int -1832963859) before hashing.
CRC_PLACEHOLDER: int = 0x92BF30ED
HEADER_SIZE: int = 24
TYPE_AUTH: int = 1
TYPE_BUSINESS: int = 2
DIRECTION_REQUEST: int = 1
DIRECTION_REPLY: int = 2

_HEADER = struct.Struct(">BBBBI8siI")
_VERSION = 1
_CHANNEL_BYTES = 8


@dataclass(frozen=True)
class TslpFrame:
    """One TSLP frame: packet type, channel name, sequence number and payload."""

    packet_type: int
    payload: bytes
    seq: int
    channel: bytes = b""
    direction: int = DIRECTION_REQUEST

    def encode(self) -> bytes:
        """Serialise the frame, filling in the CRC over header and payload."""
        if len(self.channel) > _CHANNEL_BYTES:
            message = f"Failed to encode TSLP frame: channel {self.channel!r} exceeds 8 bytes"
            raise ValueError(message)
        head = _HEADER.pack(
            _VERSION,
            self.direction,
            self.packet_type,
            0,
            len(self.payload),
            self.channel.ljust(_CHANNEL_BYTES, b"\0"),
            self.seq,
            CRC_PLACEHOLDER,
        )
        crc = zlib.crc32(head + self.payload) & 0xFFFFFFFF
        return head[:-4] + struct.pack(">I", crc) + self.payload

    @staticmethod
    def payload_length(header: bytes) -> int:
        """Return the payload length announced by a 24-byte header."""
        return int(_parse_header(header)[4])

    @classmethod
    def decode(cls, header: bytes, payload: bytes) -> TslpFrame:
        """Build a frame from a received header and the payload that followed it."""
        _version, direction, packet_type, _reserved, length, channel, seq, _crc = _parse_header(
            header
        )
        if length != len(payload):
            message = f"Failed to decode TSLP frame: expected {length} bytes, got {len(payload)}"
            raise TransportError(message)
        return cls(
            packet_type=packet_type,
            payload=payload,
            seq=seq,
            channel=channel.rstrip(b"\0"),
            direction=direction,
        )


def _parse_header(header: bytes) -> tuple[int, int, int, int, int, bytes, int, int]:
    if len(header) != HEADER_SIZE:
        message = f"Failed to decode TSLP header: {len(header)} bytes instead of {HEADER_SIZE}"
        raise TransportError(message)
    version, direction, packet_type, reserved, length, channel, seq, crc = _HEADER.unpack(header)
    if version != _VERSION:
        message = f"Failed to decode TSLP header: unsupported version {version}"
        raise TransportError(message)
    return version, direction, packet_type, reserved, length, channel, seq, crc
