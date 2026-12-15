"""TPAP transport: the TLS + SPAKE2+ protocol the Deco app uses on port 30001."""

from __future__ import annotations

from .appv2_packet import AppV2Packet
from .byte_stream import ByteStream, StreamConnector, open_tls_stream
from .client import TpapClient
from .discovery import TdpInfo, discover
from .session import TpapSession
from .session_cipher import SessionCipher
from .tmp_packet import TmpPacket
from .tslp_frame import TslpFrame

__all__ = [
    "AppV2Packet",
    "ByteStream",
    "SessionCipher",
    "StreamConnector",
    "TdpInfo",
    "TmpPacket",
    "TpapClient",
    "TpapSession",
    "TslpFrame",
    "discover",
    "open_tls_stream",
]
