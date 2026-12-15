"""Pure-Python NIST P-256 point arithmetic for the SPAKE2+ handshake.

Only affine add / multiply / encode / decode are needed; the scalar
multiplications here run a handful of times per login, so clarity beats speed.
Points are ``(x, y)`` tuples and ``None`` is the point at infinity.
"""

from __future__ import annotations

from ..exceptions import CryptoError

type Point = tuple[int, int] | None

P: int = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
A: int = P - 3
B: int = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
N: int = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G: Point = (
    0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
    0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
)

_COORD_BYTES = 32
_UNCOMPRESSED = 0x04
_COMPRESSED_PREFIXES = frozenset({0x02, 0x03})


def add(p1: Point, p2: Point) -> Point:
    """Return ``p1 + p2`` on the curve."""
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if p1 == p2:
        lam = (3 * x1 * x1 + A) * pow(2 * y1, -1, P) % P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    return (x3, (lam * (x1 - x3) - y1) % P)


def multiply(scalar: int, point: Point) -> Point:
    """Return ``scalar * point`` by double-and-add."""
    result: Point = None
    k = scalar % N
    addend = point
    while k:
        if k & 1:
            result = add(result, addend)
        addend = add(addend, addend)
        k >>= 1
    return result


def negate(point: Point) -> Point:
    """Return ``-point``."""
    if point is None:
        return None
    return (point[0], (-point[1]) % P)


def encode(point: Point) -> bytes:
    """Return the 65-byte SEC1 uncompressed encoding of a finite point."""
    if point is None:
        message = "Failed to encode point: point at infinity"
        raise CryptoError(message)
    return (
        bytes([_UNCOMPRESSED])
        + point[0].to_bytes(_COORD_BYTES, "big")
        + point[1].to_bytes(_COORD_BYTES, "big")
    )


def decode(data: bytes) -> Point:
    """Parse a SEC1 compressed or uncompressed point, rejecting points off the curve."""
    if len(data) == 1 + 2 * _COORD_BYTES and data[0] == _UNCOMPRESSED:
        x = int.from_bytes(data[1 : 1 + _COORD_BYTES], "big")
        y = int.from_bytes(data[1 + _COORD_BYTES :], "big")
    elif len(data) == 1 + _COORD_BYTES and data[0] in _COMPRESSED_PREFIXES:
        x = int.from_bytes(data[1:], "big")
        y = pow((x**3 + A * x + B) % P, (P + 1) // 4, P)
        if (y & 1) != (data[0] & 1):
            y = P - y
    else:
        message = f"Failed to decode point: unexpected encoding of {len(data)} bytes"
        raise CryptoError(message)
    if x >= P or y >= P or (y * y - (x**3 + A * x + B)) % P:
        message = "Failed to decode point: not on the P-256 curve"
        raise CryptoError(message)
    return (x, y)
