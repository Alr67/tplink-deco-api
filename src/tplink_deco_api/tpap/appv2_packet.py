"""AppV2 business packets carried as the payload of TMP data packets."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from ..exceptions import TransportError

HEADER_SIZE: int = 20
CHUNK_SIZE: int = 8156
TYPE_DATA_PUSH: int = 2
TYPE_DATA_PUSH_ACK: int = 3
TYPE_DATA_PULL: int = 4
TYPE_DATA_PULL_ACK: int = 5
FLAG_COMPRESSED: int = 0x08

_HEADER = struct.Struct(">BBHBBHiii")
_VERSION = 1
_SUBVERSION = 2


@dataclass(frozen=True)
class AppV2Packet:
    """One AppV2 packet: an opcode, a transaction id and a slice of the transaction data.

    ``crc`` is the CRC32 of the whole (possibly compressed) transaction data,
    ``total_length`` its size and ``offset`` where ``payload`` starts in it.
    """

    opcode: int
    packet_type: int
    txn_id: int
    payload: bytes = b""
    crc: int = 0
    total_length: int = 0
    offset: int = 0
    flags: int = 0

    @property
    def base_type(self) -> int:
        """Return the packet type with the compression bit cleared."""
        return self.packet_type & ~FLAG_COMPRESSED

    @property
    def is_compressed(self) -> bool:
        """Return ``True`` when the transaction data is gzip-compressed."""
        return bool(self.packet_type & FLAG_COMPRESSED)

    def encode(self) -> bytes:
        """Serialise the header followed by the payload slice."""
        head = _HEADER.pack(
            _VERSION,
            _SUBVERSION,
            self.opcode,
            self.packet_type,
            self.flags,
            self.txn_id,
            _to_i32(self.crc),
            self.total_length,
            self.offset,
        )
        return head + self.payload

    @classmethod
    def decode(cls, raw: bytes) -> AppV2Packet:
        """Parse an AppV2 packet; the payload is everything after the 20-byte header."""
        if len(raw) < HEADER_SIZE:
            message = f"Failed to decode AppV2 packet: only {len(raw)} bytes"
            raise TransportError(message)
        _v, _s, opcode, packet_type, flags, txn_id, crc, total, offset = _HEADER.unpack(
            raw[:HEADER_SIZE]
        )
        return cls(
            opcode=opcode,
            packet_type=packet_type,
            txn_id=txn_id,
            payload=raw[HEADER_SIZE:],
            crc=crc & 0xFFFFFFFF,
            total_length=total,
            offset=offset,
            flags=flags,
        )

    @classmethod
    def push_chunks(cls, opcode: int, txn_id: int, data: bytes) -> list[AppV2Packet]:
        """Split ``data`` into DATA_PUSH packets of at most :data:`CHUNK_SIZE` bytes.

        Like the app, an exact multiple of the chunk size ends with an empty chunk.
        """
        if not data:
            return [cls(opcode=opcode, packet_type=TYPE_DATA_PUSH, txn_id=txn_id)]
        crc = zlib.crc32(data) & 0xFFFFFFFF
        return [
            cls(
                opcode=opcode,
                packet_type=TYPE_DATA_PUSH,
                txn_id=txn_id,
                payload=data[offset : offset + CHUNK_SIZE],
                crc=crc,
                total_length=len(data),
                offset=offset,
            )
            for offset in range(0, len(data) + 1, CHUNK_SIZE)
        ]

    @classmethod
    def pull(cls, opcode: int, txn_id: int, offset: int) -> AppV2Packet:
        """Build a DATA_PULL asking for the reply data starting at ``offset``."""
        return cls(opcode=opcode, packet_type=TYPE_DATA_PULL, txn_id=txn_id, offset=offset)


def _to_i32(value: int) -> int:
    return int(struct.unpack(">i", struct.pack(">I", value & 0xFFFFFFFF))[0])
