"""SPAKE2+ and P-256 primitives, checked against the RFC 9383 test vector."""

from __future__ import annotations

import pytest

from tplink_deco_api.exceptions import CryptoError
from tplink_deco_api.tpap import _p256
from tplink_deco_api.tpap.spake2p import _N, derive_w0_w1, prove

_CONTEXT = b"SPAKE2+-P256-SHA256-HKDF-SHA256-HMAC-SHA256 Test Vectors"
_W0 = int("bb8e1bbcf3c48f62c08db243652ae55d3e5586053fca77102994f23ad95491b3", 16)
_W1 = int("7e945f34d78785b8a3ef44d0df5a1a97d6b3b460409a345ca7830387a74b1dba", 16)
_X = int("d1232c8e8693d02368976c174e2088851b8365d0d79a9eee709c6a05a2fad539", 16)
_Y = int("717a72348a182085109c8d3917d6c43d59b224dc6a7fc4f0483232fa6516d8b3", 16)


def _verifier_share() -> bytes:
    return _p256.encode(_p256.add(_p256.multiply(_Y, _p256.G), _p256.multiply(_W0, _N)))


def test_rfc9383_vector() -> None:
    result = prove(
        context=_CONTEXT,
        id_prover=b"client",
        id_verifier=b"server",
        w0=_W0,
        w1=_W1,
        x=_X,
        verifier_share=_verifier_share(),
    )
    assert result.share.hex().startswith("04ef3bd051bf78a2234ec0df197f7828060fe985")
    assert result.prover_confirm.hex() == (
        "926cc713504b9b4d76c9162ded04b5493e89109f6d89462cd33adc46fda27527"
    )
    assert result.expected_verifier_confirm.hex() == (
        "9747bcc4f8fe9f63defee53ac9b07876d907d55047e6ff2def2e7529089d3e68"
    )
    assert result.shared_key.hex() == (
        "0c5f8ccd1413423a54f6c1fb26ff01534a87f893779c6e68666d772bfd91f3e7"
    )
    assert "shared_key" not in repr(result)


def test_derive_w0_w1_reduces_mod_n() -> None:
    w0, w1 = derive_w0_w1(b"a@b.c/pw", b"salt", 10)
    assert 0 <= w0 < _p256.N
    assert 0 <= w1 < _p256.N
    assert (w0, w1) == derive_w0_w1(b"a@b.c/pw", b"salt", 10)


def test_compressed_and_uncompressed_decode_agree() -> None:
    point = _p256.multiply(5, _p256.G)
    assert point is not None
    prefix = 0x02 | (point[1] & 1)
    compressed = bytes([prefix]) + point[0].to_bytes(32, "big")
    assert _p256.decode(compressed) == point
    assert _p256.decode(_p256.encode(point)) == point


def test_point_helpers_handle_infinity() -> None:
    assert _p256.add(None, _p256.G) == _p256.G
    assert _p256.add(_p256.G, None) == _p256.G
    assert _p256.add(_p256.G, _p256.negate(_p256.G)) is None
    assert _p256.negate(None) is None
    assert _p256.multiply(_p256.N, _p256.G) is None
    with pytest.raises(CryptoError):
        _p256.encode(None)


@pytest.mark.parametrize(
    "data",
    [b"\x04" + b"\x00" * 64, b"\x05" + b"\x00" * 32, b"\x04\x01"],
)
def test_decode_rejects_bad_points(data: bytes) -> None:
    with pytest.raises(CryptoError):
        _p256.decode(data)


def test_degenerate_share_is_rejected() -> None:
    masked_identity = _p256.encode(_p256.multiply(_W0, _N))
    with pytest.raises(CryptoError):
        prove(
            context=b"",
            id_prover=b"",
            id_verifier=b"",
            w0=_W0,
            w1=_W1,
            x=_X,
            verifier_share=masked_identity,
        )
