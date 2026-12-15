"""TPAP session: SPAKE2+ login over TSLP auth frames, then encrypted business frames."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import struct
from typing import TYPE_CHECKING

from .._json import JsonObject, get_int, get_object, get_optional_int, get_str, loads
from ..exceptions import ApiError, AuthenticationError, TransportError
from . import _p256
from .session_cipher import SessionCipher
from .spake2p import derive_w0_w1, prove
from .tslp_frame import HEADER_SIZE, TYPE_AUTH, TYPE_BUSINESS, TslpFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from .._json import JsonValue
    from .byte_stream import ByteStream

log: logging.Logger = logging.getLogger("tplink_deco_api.tpap")

USER_HASH_MD5: int = 0
USER_HASH_SHA256: int = 1
_BUSINESS_CHANNEL = b"TMP"
_RANDOM_BYTES = 32
_SCALAR_SEED_BYTES = 40
_MAX_ITERATIONS = 1_000_000
_I32_MIN = -(2**31)
_I32_SPAN = 2**32


class TpapSession:
    """Owns one TPAP byte stream: logs in with SPAKE2+ and moves encrypted business frames."""

    def __init__(
        self, stream: ByteStream, *, random_bytes: Callable[[int], bytes] = os.urandom
    ) -> None:
        self._stream = stream
        self._random_bytes = random_bytes
        self._cipher: SessionCipher | None = None
        self._next_seq: int | None = None
        self._expires: int = 0

    @property
    def is_authenticated(self) -> bool:
        """Return ``True`` once the SPAKE2+ handshake has completed."""
        return self._cipher is not None

    @property
    def expires(self) -> int:
        """Return the session lifetime in seconds the device announced at login."""
        return self._expires

    def login(self, email: str, password: str, *, user_hash_type: int = USER_HASH_SHA256) -> None:
        """Run ``pake_register`` and ``pake_share`` and derive the business-frame cipher."""
        user_random = self._random_bytes(_RANDOM_BYTES)
        register = self._auth_call(
            {
                "sub_method": "pake_register",
                "username": _hash_username(email, user_hash_type),
                "user_random": _b64(user_random),
                "cipher_suites": [1],
                "encryption": ["aes_128_ccm"],
                "passcode_type": "userpw",
            },
            rejection_is_auth_failure=False,
        )
        if register.get("extra_crypt"):
            message = "Failed to login: the device asked for extra_crypt, which is not supported"
            raise AuthenticationError(message)
        iterations = get_int(register, "iterations")
        if not 1 <= iterations <= _MAX_ITERATIONS:
            message = f"Failed to login: implausible PBKDF2 iteration count {iterations}"
            raise AuthenticationError(message)
        dev_random = _unb64(register, "dev_random")
        w0, w1 = derive_w0_w1(
            f"{email}/{password}".encode(), _unb64(register, "dev_salt"), iterations
        )
        x = int.from_bytes(self._random_bytes(_SCALAR_SEED_BYTES), "big") % (_p256.N - 1) + 1
        context = hashlib.sha256(b"PAKE V1" + user_random + dev_random).digest()
        spake = prove(
            context=context,
            id_prover=b"",
            id_verifier=b"",
            w0=w0,
            w1=w1,
            x=x,
            verifier_share=_unb64(register, "dev_share"),
        )
        share = self._auth_call(
            {
                "sub_method": "pake_share",
                "user_share": _b64(spake.share),
                "user_confirm": _b64(spake.prover_confirm),
            },
            rejection_is_auth_failure=True,
        )
        if not hmac.compare_digest(_unb64(share, "dev_confirm"), spake.expected_verifier_confirm):
            message = "Failed to login: device confirmation does not match"
            raise AuthenticationError(message)
        self._cipher = SessionCipher.from_shared_key(spake.shared_key)
        start_seq = get_optional_int(share, "start_seq")
        self._next_seq = None if start_seq is None else _wrap_i32(start_seq + 1)
        self._expires = get_int(share, "expired")
        stok = get_str(share, "stok")
        log.info("TPAP login succeeded (stok=%s…, expires in %d s)", stok[:4], self._expires)

    def send_business(self, plaintext: bytes) -> None:
        """Encrypt ``plaintext`` and send it as a business frame on the ``TMP`` channel."""
        cipher = self._require_cipher()
        seq = self._take_seq()
        frame = TslpFrame(
            packet_type=TYPE_BUSINESS,
            payload=cipher.encrypt(seq, plaintext),
            seq=seq,
            channel=_BUSINESS_CHANNEL,
        )
        self._send(frame)

    def recv_business(self) -> bytes:
        """Receive the next business frame and return its decrypted payload."""
        cipher = self._require_cipher()
        frame = self._recv()
        if frame.packet_type != TYPE_BUSINESS:
            message = f"Failed to read business frame: got TSLP type {frame.packet_type}"
            raise TransportError(message)
        return cipher.decrypt(frame.seq, frame.payload)

    def close(self) -> None:
        """Close the underlying stream, ignoring errors from an already-dead connection."""
        self._cipher = None
        try:
            self._stream.close()
        except OSError:
            log.debug("Ignoring error while closing the TPAP stream")

    def _auth_call(
        self, params: Mapping[str, JsonValue], *, rejection_is_auth_failure: bool
    ) -> JsonObject:
        sub_method = params.get("sub_method")
        log.debug("TPAP login step %s", sub_method)
        body = json.dumps({"method": "login", "params": params}, separators=(",", ":"))
        self._send(TslpFrame(packet_type=TYPE_AUTH, payload=body.encode(), seq=self._random_i32()))
        reply = self._recv()
        try:
            parsed = loads(reply.payload)
        except ValueError as exc:
            message = f"Failed to login: {sub_method} reply is not a JSON object"
            raise AuthenticationError(message) from exc
        error_code = get_int(parsed, "error_code")
        if error_code != 0:
            log.warning("TPAP %s failed with error_code=%d", sub_method, error_code)
            if not rejection_is_auth_failure:
                raise ApiError(error_code)
            message = f"Failed to login: {sub_method} returned error_code={error_code}"
            raise AuthenticationError(message)
        return get_object(parsed, "result")

    def _take_seq(self) -> int:
        if self._next_seq is None:
            return self._random_i32()
        seq = self._next_seq
        self._next_seq = _wrap_i32(seq + 1)
        return seq

    def _random_i32(self) -> int:
        return int(struct.unpack(">i", self._random_bytes(4))[0])

    def _require_cipher(self) -> SessionCipher:
        if self._cipher is None:
            message = "Failed to use TPAP session: not authenticated, call login() first"
            raise AuthenticationError(message)
        return self._cipher

    def _send(self, frame: TslpFrame) -> None:
        try:
            self._stream.sendall(frame.encode())
        except OSError as exc:
            message = f"Failed to send TPAP frame: {exc!r}"
            raise TransportError(message) from exc

    def _recv(self) -> TslpFrame:
        header = self._recv_exact(HEADER_SIZE)
        payload = self._recv_exact(TslpFrame.payload_length(header))
        return TslpFrame.decode(header, payload)

    def _recv_exact(self, size: int) -> bytes:
        buffer = bytearray()
        while len(buffer) < size:
            try:
                chunk = self._stream.recv(size - len(buffer))
            except OSError as exc:
                message = f"Failed to read TPAP frame: {exc!r}"
                raise TransportError(message) from exc
            if not chunk:
                message = f"Failed to read TPAP frame: connection closed after {len(buffer)} bytes"
                raise TransportError(message)
            buffer += chunk
        return bytes(buffer)


def _hash_username(email: str, user_hash_type: int) -> str:
    if user_hash_type == USER_HASH_MD5:
        return hashlib.md5(email.encode(), usedforsecurity=False).hexdigest()
    return hashlib.sha256(email.encode()).hexdigest()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _unb64(data: JsonObject, key: str) -> bytes:
    try:
        return base64.b64decode(get_str(data, key), validate=True)
    except (binascii.Error, ValueError) as exc:
        message = f"Failed to login: field {key!r} is not valid base64"
        raise AuthenticationError(message) from exc


def _wrap_i32(value: int) -> int:
    return (value - _I32_MIN) % _I32_SPAN + _I32_MIN
