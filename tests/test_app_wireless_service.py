"""``AppWirelessService``: parsing 0x4009 and the IoT on/off payloads sent on 0x4008."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tplink_deco_api import AppIotNetwork, AppWirelessService, AppWirelessSettings
from tplink_deco_api.services.app_wireless_service import build_iot_payload
from tplink_deco_api.tpap import TdpInfo, TpapClient

from ._tpap_fake import FakeDevice

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tplink_deco_api._json import JsonObject, JsonValue
    from tplink_deco_api.tpap import ByteStream

_EMAIL = "owner@example.com"
_PASSWORD = "hunter22"  # noqa: S105 - fake credential for the in-memory device
_IOT_PASSWORD_B64 = "aW90LXNlY3JldA=="  # noqa: S105 - base64 of a fake "iot-secret"


def _band(*, iot_enable: bool, host_ssid: str = "SG9tZQ==") -> dict[str, JsonValue]:
    return {
        "host": {"ssid": host_ssid, "password": "aG9zdC1zZWNyZXQ=", "enable": True},
        "guest": {"ssid": "R3Vlc3Q=", "password": "", "enable": False},
        "backhaul": {"channel": 36},
        "radio": {"enable": True},
        "iot": {
            "password": _IOT_PASSWORD_B64,
            "encryption_mode": "wpa2+wpa",
            "ssid": "SG9tZV9Jb1Q=",
            "enable": iot_enable,
            "need_set_vlan": False,
            "enable_wpa3": False,
        },
    }


_RESULT: dict[str, JsonValue] = {
    "band2_4": _band(iot_enable=True),
    "band5_1": _band(iot_enable=False),
}


class _Sender:
    def __init__(self, result: JsonObject = _RESULT) -> None:
        self.result = result
        self.calls: list[tuple[int, Mapping[str, JsonValue] | None]] = []

    def __call__(self, opcode: int, payload: Mapping[str, JsonValue] | None) -> JsonObject:
        self.calls.append((opcode, payload))
        return self.result if opcode == 0x4009 else {}


def _service(sender: _Sender) -> AppWirelessService:
    return AppWirelessService(sender, clock=lambda: 1765800000.25)


def _iot(*, enable: bool) -> dict[str, JsonValue]:
    return {
        "enable": enable,
        "enable_wpa3": False,
        "encryption_mode": "wpa2+wpa",
        "need_set_vlan": False,
        "password": _IOT_PASSWORD_B64,
        "ssid": "SG9tZV9Jb1Q=",
    }


def test_parses_bands_and_decodes_iot() -> None:
    settings = _service(_Sender()).get_wireless_settings()
    assert [band.band for band in settings.bands] == ["band2_4", "band5_1"]
    band2 = settings.get("band2_4")
    assert band2 is not None
    assert band2.host_ssid == "Home"
    assert band2.host_enable is True
    assert band2.guest_enable is False
    assert band2.iot == AppIotNetwork(
        ssid="Home_IoT",
        enable=True,
        encryption_mode="wpa2+wpa",
        enable_wpa3=False,
        need_set_vlan=False,
        password="iot-secret",  # noqa: S106 - decoded fake value
    )
    assert settings.iot_enabled is True
    assert settings.get("band6") is None


def test_repr_hides_iot_password() -> None:
    settings = _service(_Sender()).get_wireless_settings()
    assert "iot-secret" not in repr(settings)
    assert "Home_IoT" in repr(settings)


def test_band_without_iot_and_iot_disabled_everywhere() -> None:
    band = {"host": {"enable": True}, "guest": {}}
    settings = AppWirelessSettings.from_api({"band2_4": band, "band5_1": "bogus"})
    assert [b.band for b in settings.bands] == ["band2_4"]
    assert settings.bands[0].iot is None
    assert settings.iot_enabled is False


def test_turn_off_sends_only_iot_of_each_band_with_app_wrapper() -> None:
    sender = _Sender()
    _service(sender).set_iot_network(enable=False)
    assert sender.calls[0] == (0x4009, None)
    assert sender.calls[1] == (
        0x4008,
        {
            "params": {
                "band2_4": {"iot": _iot(enable=False)},
                "band5_1": {"iot": _iot(enable=False)},
            },
            "config_version": 1765800000250,
        },
    )


def test_turn_off_includes_band5_2_and_vlan_and_skips_missing_iot() -> None:
    band5_2 = _band(iot_enable=True)
    iot = band5_2["iot"]
    assert isinstance(iot, dict)
    iot["vlan_id"] = 20
    iot["has_set"] = True
    payload = build_iot_payload(
        {"band2_4": {"host": {}}, "band5_2": band5_2, "band6": _band(iot_enable=True)},
        enable=False,
    )
    assert payload == {
        "band2_4": {"iot": {"enable": False}},
        "band5_2": {"iot": {**_iot(enable=False), "vlan_id": 20}},
    }


def test_turn_on_sends_band2_4_only() -> None:
    assert build_iot_payload(_RESULT, enable=True) == {"band2_4": {"iot": _iot(enable=True)}}


def test_rejects_router_without_2g_or_5g_bands() -> None:
    with pytest.raises(ValueError, match=r"no 2\.4 or 5 GHz band"):
        build_iot_payload({"band6": _band(iot_enable=True)}, enable=False)


def test_tpap_client_exposes_wireless_service() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    reply = json.dumps({"result": _RESULT, "error_code": 0}).encode()
    device.handlers[0x4009] = lambda _p: reply
    device.handlers[0x4008] = lambda _p: b'{"result":{},"error_code":0}'

    def connector(_host: str, _port: int, _timeout: float) -> ByteStream:
        return device

    def discoverer(_host: str) -> TdpInfo:
        return TdpInfo(port=30001, owner="", user_hash_type=1)

    client = TpapClient(
        "10.0.0.1",
        _EMAIL,
        _PASSWORD,
        connector=connector,
        discoverer=discoverer,
        verify_owner=False,
    )
    with client:
        assert client.wireless.get_wireless_settings().iot_enabled is True
        client.wireless.set_iot_network(enable=False)
    sent = json.loads(device.requests[-2][1])
    assert device.requests[-2][0] == 0x4008
    assert sent["params"] == {
        "band2_4": {"iot": _iot(enable=False)},
        "band5_1": {"iot": _iot(enable=False)},
    }
    assert isinstance(sent["config_version"], int)
