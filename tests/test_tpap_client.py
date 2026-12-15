"""``TpapClient`` and ``TpapSession`` end to end against the in-memory fake Deco."""

from __future__ import annotations

import hashlib
import json
import zlib
from typing import TYPE_CHECKING

import pytest

from tplink_deco_api import ApiError, AuthenticationError, DecoClient, TransportError
from tplink_deco_api.tpap import TdpInfo, TpapClient, TpapSession
from tplink_deco_api.tpap.appv2_packet import (
    CHUNK_SIZE,
    FLAG_COMPRESSED,
    TYPE_DATA_PULL_ACK,
    AppV2Packet,
)
from tplink_deco_api.tpap.tmp_packet import TmpPacket

from ._tpap_fake import TOKEN, FakeDevice

if TYPE_CHECKING:
    from collections.abc import Callable

    from tplink_deco_api._json import JsonValue
    from tplink_deco_api.tpap import ByteStream

_EMAIL = "owner@example.com"
_PASSWORD = "hunter22"  # noqa: S105 - fake credential for the in-memory device
_OWNER = hashlib.md5(_EMAIL.encode()).hexdigest()


def _client(device: FakeDevice, **kwargs: object) -> TpapClient:
    owner = str(kwargs.pop("owner", _OWNER))
    hash_type = int(str(kwargs.pop("user_hash_type", 1)))
    connected: list[tuple[str, int, float]] = []

    def connector(host: str, port: int, timeout: float) -> ByteStream:
        connected.append((host, port, timeout))
        return device

    def discoverer(host: str) -> TdpInfo:
        assert host == "10.0.0.1"
        return TdpInfo(port=30001, owner=owner, user_hash_type=hash_type)

    client = TpapClient(
        "10.0.0.1",
        _EMAIL,
        _PASSWORD,
        connector=connector,
        discoverer=discoverer,
        verify_owner=bool(kwargs.pop("verify_owner", True)),
        port=kwargs.pop("port", None),  # type: ignore[arg-type]
    )
    client.connected = connected  # type: ignore[attr-defined]
    return client


def test_login_opens_token_and_request_returns_result() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    device.handlers[0x42F0] = lambda _p: b'{"result":{"band5":{"channel":48}},"error_code":0}'
    with _client(device) as client:
        assert client.is_authenticated()
        assert client.tdp_info is not None
        assert client.connected == [("10.0.0.1", 30001, 15.0)]  # type: ignore[attr-defined]
        assert client.request(0x42F0) == {"band5": {"channel": 48}}
        assert "authenticated=True" in repr(client)
    assert device.closed
    assert not client.is_authenticated()
    assert [op for op, _ in device.requests] == [1, 2, 0x42F0, 3]
    assert device.requests[1] == (2, TOKEN)
    assert device.requests[3] == (3, TOKEN)
    assert device.requests[2] == (0x42F0, b"")
    register = device.auth_requests[0]
    assert register["username"] == hashlib.sha256(_EMAIL.encode()).hexdigest()
    assert register["passcode_type"] == "userpw"


def test_request_serialises_payload_compactly() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    device.handlers[0x42F1] = lambda _p: b'{"result":{"countdown":5},"error_code":0}'
    with _client(device) as client:
        assert client.request(0x42F1, {"params": {"a": 1}}) == {"countdown": 5}
    assert device.requests[2] == (0x42F1, b'{"params":{"a":1}}')


def test_md5_username_and_explicit_port_without_discovery() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    client = _client(device, port=31000, verify_owner=False, user_hash_type=0)
    client.login()
    assert client.tdp_info is None
    assert client.connected == [("10.0.0.1", 31000, 15.0)]  # type: ignore[attr-defined]
    assert device.auth_requests[0]["username"] == hashlib.sha256(_EMAIL.encode()).hexdigest()
    client.close()
    client.close()

    md5_device = FakeDevice(_EMAIL, _PASSWORD)
    with _client(md5_device, user_hash_type=0):
        pass
    assert md5_device.auth_requests[0]["username"] == _OWNER


def test_owner_mismatch_refuses_before_connecting() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    client = _client(device, owner="0" * 32)
    with pytest.raises(AuthenticationError, match="not bound"):
        client.login()
    assert client.connected == []  # type: ignore[attr-defined]
    assert device.auth_requests == []


def test_random_business_seq_without_start_seq() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    with _client(device):
        pass
    assert len(set(device.business_seqs)) == len(device.business_seqs) == 3


def test_start_seq_increments() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD, start_seq=2**31 - 2)
    with _client(device):
        pass
    assert device.business_seqs == [2**31 - 1, -(2**31), -(2**31) + 1]


def test_large_request_and_reply_are_chunked() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD, control_before_reply=True)
    big_reply = json.dumps({"result": {"blob": "z" * (CHUNK_SIZE * 2 + 10)}, "error_code": 0})
    device.handlers[0x1234] = lambda payload: big_reply.encode() if payload else b""
    with _client(device) as client:
        result = client.request(0x1234, {"data": "y" * (CHUNK_SIZE + 5)})
    assert result == {"blob": "z" * (CHUNK_SIZE * 2 + 10)}
    assert len(device.requests[2][1]) > CHUNK_SIZE


def test_compressed_reply_after_push_ack_is_pulled_and_inflated() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD, compress=True, push_ack_last=True)
    device.handlers[0x42F2] = lambda _p: b'{"result":{"status":"success"},"error_code":0}'
    with _client(device) as client:
        assert client.request(0x42F2) == {"status": "success"}
        assert client.request_raw(3, b"") == b""


def test_error_code_in_reply_raises_api_error() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    device.handlers[0x42F1] = lambda _p: b'{"error_code":-1001}'
    device.handlers[0x42F3] = lambda _p: b"[1]"
    with _client(device) as client:
        with pytest.raises(ApiError) as caught:
            client.request(0x42F1, {})
        assert caught.value.error_code == -1001
        with pytest.raises(TransportError, match="not a JSON object"):
            client.request(0x42F3)


def test_wrong_password_raises_authentication_error() -> None:
    device = FakeDevice(_EMAIL, "different")
    with pytest.raises(AuthenticationError, match="pake_share returned error_code=-40401"):
        _client(device).login()
    assert device.closed


def test_register_error_raises_api_error() -> None:
    with pytest.raises(ApiError) as caught:
        TpapSession(FakeDevice(_EMAIL, _PASSWORD, register_error=-40210)).login(_EMAIL, _PASSWORD)
    assert caught.value.error_code == -40210


def test_extra_crypt_is_rejected() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD, register_extra={"extra_crypt": {"type": "x"}})
    with pytest.raises(AuthenticationError, match="extra_crypt"):
        TpapSession(device).login(_EMAIL, _PASSWORD)


def test_bad_iterations_and_base64_are_rejected() -> None:
    with pytest.raises(AuthenticationError, match="iteration"):
        TpapSession(FakeDevice(_EMAIL, _PASSWORD, register_extra={"iterations": 0})).login(
            _EMAIL, _PASSWORD
        )
    with pytest.raises(AuthenticationError, match="base64"):
        TpapSession(FakeDevice(_EMAIL, _PASSWORD, register_extra={"dev_salt": "@@"})).login(
            _EMAIL, _PASSWORD
        )


def test_business_calls_require_login() -> None:
    session = TpapSession(FakeDevice(_EMAIL, _PASSWORD))
    with pytest.raises(AuthenticationError):
        session.send_business(b"x")
    with pytest.raises(AuthenticationError):
        session.recv_business()
    client = _client(FakeDevice(_EMAIL, _PASSWORD))
    with pytest.raises(AuthenticationError):
        client.request(1)


class _BrokenStream:
    def __init__(self, replies: list[bytes], *, fail_send: bool = False) -> None:
        self._replies = replies
        self._fail_send = fail_send

    def sendall(self, _data: bytes, /) -> None:
        if self._fail_send:
            raise ConnectionResetError

    def recv(self, size: int, /) -> bytes:
        if not self._replies:
            raise TimeoutError
        return self._replies.pop(0)[:size]

    def close(self) -> None:
        raise OSError


def test_transport_failures_are_wrapped() -> None:
    with pytest.raises(TransportError, match="send"):
        TpapSession(_BrokenStream([], fail_send=True)).login(_EMAIL, _PASSWORD)
    with pytest.raises(TransportError, match="read"):
        TpapSession(_BrokenStream([])).login(_EMAIL, _PASSWORD)
    with pytest.raises(TransportError, match="closed"):
        TpapSession(_BrokenStream([b""])).login(_EMAIL, _PASSWORD)
    TpapSession(_BrokenStream([])).close()


def test_non_json_auth_reply_is_an_authentication_error() -> None:
    from tplink_deco_api.tpap import TslpFrame

    frame = TslpFrame(packet_type=1, payload=b"nope", seq=1).encode()
    with pytest.raises(AuthenticationError, match="not a JSON object"):
        TpapSession(_BrokenStream([frame[:24], frame[24:]])).login(_EMAIL, _PASSWORD)


def test_auth_frame_on_business_path_is_rejected() -> None:
    from tplink_deco_api.tpap import TslpFrame

    device = FakeDevice(_EMAIL, _PASSWORD)
    session = TpapSession(device)
    session.login(_EMAIL, _PASSWORD)
    device._out += TslpFrame(packet_type=1, payload=b"{}", seq=1).encode()
    with pytest.raises(TransportError, match="TSLP type 1"):
        session.recv_business()


def test_constructor_validates_credentials() -> None:
    with pytest.raises(ValueError, match="required"):
        TpapClient("10.0.0.1", "", "pw")


def test_deco_client_app_builds_tpap_client() -> None:
    deco = DecoClient("10.0.0.1", "admin", "pw")
    app = deco.app(_EMAIL, timeout=3.0)
    assert isinstance(app, TpapClient)
    assert app._password == "pw"  # noqa: S105 - fake credential passed above
    assert app._timeout == 3.0


class _ScriptedDevice(FakeDevice):
    """Answers opcode 0x5000 with whatever TMP packets ``script`` builds."""

    def __init__(self, script: Callable[[AppV2Packet], list[TmpPacket]]) -> None:
        super().__init__(_EMAIL, _PASSWORD)
        self.script = script
        self.fail_free = False

    def _handle_appv2(self, packet: AppV2Packet) -> None:
        if packet.opcode == 3 and self.fail_free:
            self._out += b"\x09" * 24
            return
        if packet.opcode < 0x5000:
            super()._handle_appv2(packet)
            return
        for tmp in self.script(packet):
            self._send_tmp(tmp.encode())


def _ack(request: AppV2Packet, payload: bytes, **fields: int) -> TmpPacket:
    packet = AppV2Packet(
        opcode=request.opcode,
        packet_type=fields.pop("packet_type", TYPE_DATA_PULL_ACK),
        txn_id=request.txn_id,
        payload=payload,
        crc=fields.pop("crc", zlib.crc32(payload)),
        total_length=fields.pop("total_length", len(payload)),
        offset=fields.pop("offset", 0),
    )
    return TmpPacket(packet_type=5, payload=packet.encode(), seq=1)


@pytest.mark.parametrize(
    ("script", "error", "match"),
    [
        (lambda _r: [TmpPacket(packet_type=5, error_code=7, seq=1)], ApiError, "error_code=7"),
        (lambda r: [_ack(r, b"x", packet_type=9)], TransportError, "packet type 9"),
        (lambda r: [_ack(r, b"x", crc=1)], TransportError, "CRC32"),
        (lambda r: [_ack(r, b"x", total_length=5)], TransportError, "unaligned"),
        (
            lambda r: [_ack(r, b"x" * CHUNK_SIZE, total_length=CHUNK_SIZE + 1)] * 2,
            TransportError,
            "bad chunk",
        ),
        (lambda r: [_ack(r, b"xy", total_length=1)], TransportError, "got 2 of 1"),
        (
            lambda r: [_ack(r, b"notgzip", packet_type=TYPE_DATA_PULL_ACK | FLAG_COMPRESSED)],
            TransportError,
            "gzip",
        ),
        (
            lambda _r: [TmpPacket(packet_type=2, is_control=True)] * 16,
            TransportError,
            "no matching",
        ),
    ],
)
def test_reply_errors(
    script: Callable[[AppV2Packet], list[TmpPacket]], error: type[Exception], match: str
) -> None:
    device = _ScriptedDevice(script)
    with _client(device) as client, pytest.raises(error, match=match):
        client.request_raw(0x5000)


def test_empty_reply_is_empty_result_and_close_tolerates_free_failure() -> None:
    device = _ScriptedDevice(lambda r: [_ack(r, b"", crc=0)])
    client = _client(device)
    client.login()
    assert client.request(0x5000) == {}
    assert client.channels is client.channels
    device.fail_free = True
    client.close()
    assert device.closed


def test_token_failure_closes_session() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)

    def verify(_payload: bytes) -> bytes:
        message = "boom"
        raise TransportError(message)

    device.handlers[2] = verify
    with pytest.raises(TransportError, match="boom"):
        _client(device).login()
    assert device.closed


def test_device_confirmation_mismatch() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    original = device._share

    def tampered(params: dict[str, JsonValue]) -> dict[str, JsonValue]:
        reply = original(params)
        result = reply["result"]
        assert isinstance(result, dict)
        result["dev_confirm"] = "AAAA"
        return reply

    device._share = tampered  # type: ignore[method-assign]
    session = TpapSession(device)
    with pytest.raises(AuthenticationError, match="confirmation"):
        session.login(_EMAIL, _PASSWORD)
    assert session.expires == 0


def test_session_reports_expiry() -> None:
    session = TpapSession(FakeDevice(_EMAIL, _PASSWORD))
    session.login(_EMAIL, _PASSWORD)
    assert session.is_authenticated
    assert session.expires == 3600


def test_open_tls_stream_wraps_errors_and_skips_verification() -> None:
    from unittest import mock

    from tplink_deco_api.tpap import open_tls_stream

    with (
        mock.patch("socket.create_connection", side_effect=ConnectionRefusedError),
        pytest.raises(TransportError, match=r"connect to 10\.0\.0\.1:30001"),
    ):
        open_tls_stream("10.0.0.1", 30001, 1.0)
    raw = mock.Mock()
    with (
        mock.patch("socket.create_connection", return_value=raw) as connect,
        mock.patch("ssl.SSLContext.wrap_socket", return_value="tls") as wrap,
    ):
        assert open_tls_stream("10.0.0.1", 30001, 2.0) == "tls"
    connect.assert_called_once_with(("10.0.0.1", 30001), timeout=2.0)
    assert wrap.call_args.args[0] is raw


def test_udp_discovery_exchange() -> None:
    from unittest import mock

    from tplink_deco_api.tpap import discover

    sock = mock.MagicMock()
    sock.__enter__.return_value = sock
    body = b'{"result":{"tpap":{"port":30001}}}'
    sock.recvfrom.return_value = (
        b"\x02\x00\x00\x01" + len(body).to_bytes(2, "big") + b"\x00" * 10 + body,
        ("h", 1),
    )
    with mock.patch("socket.socket", return_value=sock):
        assert discover("10.0.0.1").port == 30001
    sock.settimeout.assert_called_once_with(3.0)
    sock.recvfrom.side_effect = TimeoutError
    with (
        mock.patch("socket.socket", return_value=sock),
        pytest.raises(TransportError, match="discover"),
    ):
        discover("10.0.0.1")
