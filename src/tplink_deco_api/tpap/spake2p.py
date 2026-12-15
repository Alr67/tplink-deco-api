"""SPAKE2+ prover side (RFC 9383, P256-SHA256-HKDF-SHA256-HMAC-SHA256)."""

from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..exceptions import CryptoError
from . import _p256

_M: _p256.Point = _p256.decode(
    bytes.fromhex("02886e2f97ace46e55ba9dd7242579f2993b64e16ef3dcab95afd497333d8fa12f")
)
_N: _p256.Point = _p256.decode(
    bytes.fromhex("03d8bbd6c639c62937b04d997f38c3770719c629d7014d49a24b4f98baa1292b49")
)
_W_BYTES = 40
_SCALAR_BYTES = 32


@dataclass(frozen=True, repr=False)
class Spake2pResult:
    """Prover share, both confirmation MACs and the shared key of one SPAKE2+ run."""

    share: bytes
    prover_confirm: bytes
    expected_verifier_confirm: bytes
    shared_key: bytes

    def __repr__(self) -> str:
        return f"Spake2pResult(share={self.share.hex()[:16]}…)"


def derive_w0_w1(passcode: bytes, salt: bytes, iterations: int) -> tuple[int, int]:
    """Stretch ``passcode`` into the ``w0`` / ``w1`` scalars with PBKDF2-HMAC-SHA256."""
    stretched = hashlib.pbkdf2_hmac("sha256", passcode, salt, iterations, 2 * _W_BYTES)
    w0 = int.from_bytes(stretched[:_W_BYTES], "big") % _p256.N
    w1 = int.from_bytes(stretched[_W_BYTES:], "big") % _p256.N
    return w0, w1


def prove(  # noqa: PLR0913 - the RFC 9383 transcript has exactly these inputs
    *,
    context: bytes,
    id_prover: bytes,
    id_verifier: bytes,
    w0: int,
    w1: int,
    x: int,
    verifier_share: bytes,
) -> Spake2pResult:
    """Run the prover side against the verifier's share ``Y`` and derive the confirmations."""
    x_point = _p256.add(_p256.multiply(x, _p256.G), _p256.multiply(w0, _M))
    y_point = _p256.decode(verifier_share)
    unmasked = _p256.add(y_point, _p256.negate(_p256.multiply(w0, _N)))
    z_point = _p256.multiply(x, unmasked)
    v_point = _p256.multiply(w1, unmasked)
    if z_point is None or v_point is None:
        message = "Failed to run SPAKE2+: degenerate shared point"
        raise CryptoError(message)
    x_bytes = _p256.encode(x_point)
    y_bytes = _p256.encode(y_point)
    items = (
        context,
        id_prover,
        id_verifier,
        _p256.encode(_M),
        _p256.encode(_N),
        x_bytes,
        y_bytes,
        _p256.encode(z_point),
        _p256.encode(v_point),
        w0.to_bytes(_SCALAR_BYTES, "big"),
    )
    transcript = b"".join(struct.pack("<Q", len(item)) + item for item in items)
    k_main = hashlib.sha256(transcript).digest()
    confirmation = hkdf_sha256(k_main, b"ConfirmationKeys", 64)
    kcp, kcv = confirmation[:32], confirmation[32:]
    return Spake2pResult(
        share=x_bytes,
        prover_confirm=hmac.new(kcp, y_bytes, hashlib.sha256).digest(),
        expected_verifier_confirm=hmac.new(kcv, x_bytes, hashlib.sha256).digest(),
        shared_key=hkdf_sha256(k_main, b"SharedKey", 32),
    )


def hkdf_sha256(ikm: bytes, info: bytes, length: int, salt: bytes | None = None) -> bytes:
    """Return ``length`` bytes of HKDF-SHA256 output."""
    return HKDF(hashes.SHA256(), length, salt, info).derive(ikm)
