"""The byte-stream contract the TPAP session talks through, plus the default TLS connector."""

from __future__ import annotations

import logging
import socket
import ssl
from typing import TYPE_CHECKING, Protocol

from ..exceptions import TransportError

if TYPE_CHECKING:
    from collections.abc import Callable

log: logging.Logger = logging.getLogger("tplink_deco_api.tpap")


class ByteStream(Protocol):
    """Minimal blocking stream API; ``ssl.SSLSocket`` satisfies it and tests fake it."""

    def sendall(self, data: bytes, /) -> None:
        """Send every byte of ``data``."""

    def recv(self, size: int, /) -> bytes:
        """Return up to ``size`` bytes; ``b""`` once the peer closed the stream."""

    def close(self) -> None:
        """Release the connection."""


type StreamConnector = Callable[[str, int, float], ByteStream]


def open_tls_stream(host: str, port: int, timeout: float) -> ByteStream:
    """Open a TLS connection to the router without verifying its self-signed certificate.

    The app does the same (an accept-all trust manager); SPAKE2+ authenticates the
    device instead, since only the real router can produce the matching confirmation.
    """
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    log.debug("Opening TPAP TLS connection to %s:%d", host, port)
    try:
        raw = socket.create_connection((host, port), timeout=timeout)
        return context.wrap_socket(raw, server_hostname=host)
    except OSError as exc:
        message = f"Failed to connect to {host}:{port}: {exc!r}"
        raise TransportError(message) from exc
