"""AES-128-CCM cipher protecting TSLP business frames after the SPAKE2+ login."""

from __future__ import annotations

import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from ..exceptions import CryptoError
from .spake2p import hkdf_sha256

_KEY_BYTES = 16
_IV_BYTES = 12
_NONCE_PREFIX_BYTES = 8
_TAG_BYTES = 16


class SessionCipher:
    """Encrypts and decrypts business payloads; the nonce binds each frame's TSLP sequence."""

    def __init__(self, key: bytes, iv: bytes) -> None:
        self._aead = AESCCM(key, tag_length=_TAG_BYTES)
        self._nonce_prefix = iv[:_NONCE_PREFIX_BYTES]

    def __repr__(self) -> str:
        return "SessionCipher(<redacted>)"

    @classmethod
    def from_shared_key(cls, shared_key: bytes) -> SessionCipher:
        """Derive the AES key and IV from the SPAKE2+ shared key with HKDF-SHA256."""
        key = hkdf_sha256(
            shared_key, b"tp-kdf-info-aes128-key", _KEY_BYTES, b"tp-kdf-salt-aes128-key"
        )
        iv = hkdf_sha256(shared_key, b"tp-kdf-info-aes128-iv", _IV_BYTES, b"tp-kdf-salt-aes128-iv")
        return cls(key, iv)

    def encrypt(self, seq: int, plaintext: bytes) -> bytes:
        """Return ``ciphertext || tag`` for a frame sent with TSLP sequence ``seq``."""
        return self._aead.encrypt(self._nonce(seq), plaintext, None)

    def decrypt(self, seq: int, ciphertext: bytes) -> bytes:
        """Authenticate and decrypt a frame received with TSLP sequence ``seq``."""
        try:
            return self._aead.decrypt(self._nonce(seq), ciphertext, None)
        except InvalidTag as exc:
            message = f"Failed to decrypt TPAP frame: authentication tag mismatch (seq={seq})"
            raise CryptoError(message) from exc

    def _nonce(self, seq: int) -> bytes:
        return self._nonce_prefix + struct.pack(">i", seq)
