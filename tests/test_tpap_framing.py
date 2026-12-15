"""Byte-level codecs of the TPAP stack: TSLP, TMP v1, AppV2 and TDP discovery."""

from __future__ import annotations

import zlib

import pytest

from tplink_deco_api.exceptions import CryptoError, TransportError
from tplink_deco_api.tpap import AppV2Packet, SessionCipher, TdpInfo, TmpPacket, TslpFrame
from tplink_deco_api.tpap.appv2_packet import CHUNK_SIZE, TYPE_DATA_PULL, TYPE_DATA_PUSH
from tplink_deco_api.tpap.discovery import (
    CRC_PLACEHOLDER as TDP_PLACEHOLDER,
)
from tplink_deco_api.tpap.discovery import (
    build_discovery_packet,
    discover,
    parse_discovery_reply,
)
from tplink_deco_api.tpap.tmp_packet import CRC_PLACEHOLDER as TMP_PLACEHOLDER
from tplink_deco_api.tpap.tslp_frame import CRC_PLACEHOLDER as TSLP_PLACEHOLDER

# Produced by the live-verified prototype for the same inputs.
_TSLP_AUTH_HEADER = "01010100000000120000000000000000000030398c57240a"
_TSLP_BUSINESS = "0101020000000003544d500000000000fffffffb0a35d97a78797a"
_TMP_HELLO = "0101050000050000000000010381dd0668656c6c6f"
_APPV2_GET = "010242f002000001000000000000000000000000"


def test_crc_placeholders_match_the_app_constants() -> None:
    assert TSLP_PLACEHOLDER == -1832963859 & 0xFFFFFFFF
    assert TMP_PLACEHOLDER == 0x5A6B7C8D
    assert TDP_PLACEHOLDER == 0x5A6B7C8D


def test_tslp_known_good_frames() -> None:
    auth = TslpFrame(packet_type=1, payload=b'{"method":"login"}', seq=12345).encode()
    assert auth[:24].hex() == _TSLP_AUTH_HEADER
    business = TslpFrame(packet_type=2, payload=b"xyz", seq=-5, channel=b"TMP").encode()
    assert business.hex() == _TSLP_BUSINESS


def test_tslp_round_trip_and_errors() -> None:
    raw = TslpFrame(packet_type=2, payload=b"abc", seq=9, channel=b"TMP").encode()
    assert TslpFrame.payload_length(raw[:24]) == 3
    frame = TslpFrame.decode(raw[:24], raw[24:])
    assert (frame.packet_type, frame.payload, frame.seq, frame.channel) == (2, b"abc", 9, b"TMP")
    with pytest.raises(TransportError):
        TslpFrame.decode(raw[:24], b"ab")
    with pytest.raises(TransportError):
        TslpFrame.payload_length(raw[:10])
    with pytest.raises(TransportError):
        TslpFrame.payload_length(b"\x02" + raw[1:24])
    with pytest.raises(ValueError, match="exceeds 8 bytes"):
        TslpFrame(packet_type=2, payload=b"", seq=1, channel=b"TOOLONGNAME").encode()


def test_tslp_crc_covers_header_and_payload() -> None:
    raw = TslpFrame(packet_type=1, payload=b"p", seq=1).encode()
    seeded = raw[:20] + TSLP_PLACEHOLDER.to_bytes(4, "big") + raw[24:]
    assert int.from_bytes(raw[20:24], "big") == zlib.crc32(seeded)


def test_tmp_known_good_and_round_trip() -> None:
    packet = TmpPacket(packet_type=5, payload=b"hello", seq=1)
    assert packet.encode().hex() == _TMP_HELLO
    assert TmpPacket.decode(packet.encode()) == packet
    control = TmpPacket(packet_type=3, is_control=True)
    assert control.encode() == b"\x01\x01\x03\x00"
    assert TmpPacket.decode(control.encode()) == control
    with pytest.raises(TransportError):
        TmpPacket.decode(b"\x01\x01")
    with pytest.raises(TransportError):
        TmpPacket.decode(packet.encode()[:-1])


def test_appv2_known_good_and_round_trip() -> None:
    (get,) = AppV2Packet.push_chunks(0x42F0, 1, b"")
    assert get.encode().hex() == _APPV2_GET
    big_crc = AppV2Packet(opcode=2, packet_type=5 | 8, txn_id=3, payload=b"x", crc=0xFFFFFFFF)
    decoded = AppV2Packet.decode(big_crc.encode())
    assert decoded == big_crc
    assert decoded.is_compressed
    assert decoded.base_type == 5
    with pytest.raises(TransportError):
        AppV2Packet.decode(b"\x01\x02")


def test_appv2_push_is_chunked_like_the_app() -> None:
    data = bytes(range(256)) * 64
    chunks = AppV2Packet.push_chunks(7, 4, data)
    assert [c.offset for c in chunks] == [0, CHUNK_SIZE, 2 * CHUNK_SIZE]
    assert b"".join(c.payload for c in chunks) == data
    assert {c.crc for c in chunks} == {zlib.crc32(data)}
    assert {c.total_length for c in chunks} == {len(data)}
    assert {c.packet_type for c in chunks} == {TYPE_DATA_PUSH}
    exact = AppV2Packet.push_chunks(7, 4, b"a" * CHUNK_SIZE)
    assert [len(c.payload) for c in exact] == [CHUNK_SIZE, 0]
    pull = AppV2Packet.pull(7, 4, CHUNK_SIZE)
    assert (pull.packet_type, pull.offset, pull.payload) == (TYPE_DATA_PULL, CHUNK_SIZE, b"")


def test_session_cipher_round_trip_and_tamper() -> None:
    cipher = SessionCipher.from_shared_key(b"k" * 32)
    sealed = cipher.encrypt(-42, b"secret")
    assert len(sealed) == len(b"secret") + 16
    assert cipher.decrypt(-42, sealed) == b"secret"
    assert "redacted" in repr(cipher)
    with pytest.raises(CryptoError):
        cipher.decrypt(-41, sealed)


_TDP_REPLY_JSON = (
    b'{"error_code":0,"result":{"device_model":"X50","mac":"AA-BB-CC-DD-EE-FF","role":"master",'
    b'"owner":"8b1a9953c4611296a827abf8c47804d7","tpap":{"port":30001,"tls":2,"pake":[2,3],'
    b'"noc":false,"dac":true,"user_hash_type":1}}}'
)


def test_discovery_packet_checksum() -> None:
    packet = build_discovery_packet(0x01020304)
    assert packet[:12].hex() == "02000001000011000102030" + "4"
    seeded = packet[:12] + TDP_PLACEHOLDER.to_bytes(4, "big")
    assert int.from_bytes(packet[12:16], "big") == zlib.crc32(seeded)


def test_discovery_reply_parsing_and_owner_check() -> None:
    header = build_discovery_packet(1)[:4] + len(_TDP_REPLY_JSON).to_bytes(2, "big")
    datagram = header + b"\x00" * 10 + _TDP_REPLY_JSON
    seen: list[tuple[str, int]] = []

    def exchange(packet: bytes, host: str, port: int, timeout: float) -> bytes:
        assert len(packet) == 16
        assert timeout == 1.0
        seen.append((host, port))
        return datagram

    info = discover("192.168.0.1", timeout=1.0, exchange=exchange)
    assert seen == [("192.168.0.1", 20002)]
    assert info == TdpInfo(
        port=30001,
        tls=2,
        pake=(2, 3),
        user_hash_type=1,
        noc=False,
        dac=True,
        owner="8b1a9953c4611296a827abf8c47804d7",
        mac="AA-BB-CC-DD-EE-FF",
        model="X50",
        role="master",
    )
    assert info.is_owned_by("Hello")
    assert not info.is_owned_by("someone@else")


def test_discovery_reply_errors() -> None:
    with pytest.raises(TransportError):
        parse_discovery_reply(b"short")
    with pytest.raises(TransportError):
        parse_discovery_reply(b"\x02\x00\x00\x01\x00\x03" + b"\x00" * 10 + b"[1]")
