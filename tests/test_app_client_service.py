"""``AppClientService``: parsing 0x4012 / 0x400F and the link-priority payload sent on 0x4013."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tplink_deco_api import (
    AppClient,
    AppClientService,
    AppLinkPriority,
    AppNode,
    BandReading,
)
from tplink_deco_api.models.app_client import band_from_signal
from tplink_deco_api.services._client_bean import build_link_priority, serialize_client
from tplink_deco_api.tpap import TdpInfo, TpapClient

from ._tpap_fake import FakeDevice

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tplink_deco_api._json import JsonObject, JsonValue
    from tplink_deco_api.tpap import ByteStream

_EMAIL = "owner@example.com"
_PASSWORD = "hunter22"  # noqa: S105 - fake credential for the in-memory device
_MAIN = "AAAA000000000000000000000000000000000001"
_UPSTAIRS = "AAAA000000000000000000000000000000000002"


def _signal(band2_4: int, band5: int) -> dict[str, JsonValue]:
    return {"band5": band5, "band2_4": band2_4}


def _camera(mac: str, *, connection_type: str, device_id: str, rssi: int) -> dict[str, JsonValue]:
    return {
        "brand": "Aqara",
        "speed_limit": {
            "upload": {"is_custom": False, "speed": -1},
            "download": {"is_custom": False, "speed": -1},
            "enable": False,
        },
        "access_host": "1",
        "first_connected": False,
        "ip": "192.0.2.6",
        "client_mesh": False,
        "online_time": 1532,
        "extra_realtime_status": ["camera_security_local_only_mode"],
        "enable_priority": False,
        "has_set_client_type": False,
        "interface": "main",
        "mac": mac,
        "space_id": "1",
        "custom_client_type": "IP Camera",
        "wire_type": "wireless",
        "access_time": "0",
        "link_priority": {"band_auto": True, "device_auto": True},
        "linked_device_info": {
            "rx_rate_list": _signal(58, 0),
            "signal_strength": _signal(rssi, 0),
            "tx_rate_list": _signal(39, 0),
            "connection_type": [connection_type],
            "bandwidth": "20",
            "signal_level": _signal(3, 0),
            "device_id": device_id,
            "encryption_mode": "WPA2",
            "mimo": 1,
            "wireless_ver": "802.11n",
        },
        "time_period": 0,
        "enable_isolation": False,
        "online": True,
        "remain_time": 0,
        "client_type": "iot_device",
        "owner_id": "",
        "name": "Q2FtZXJh",
    }


_OFFLINE: dict[str, JsonValue] = {
    "mac": "78-4F-43-66-2C-C1",
    "name": "TGFwdG9w",
    "online": False,
    "access_time": "1796603253",
    "last_online_time": "1796603253",
    "wire_type": "unknown",
    "client_type": "pc",
    "link_priority": {"band": ["band5"], "band_auto": False, "device_auto": True},
}

_CLIENTS: dict[str, JsonValue] = {
    "speed_limit_count_max": 64,
    "client_list": [
        _camera("02-00-00-00-00-0A", connection_type="UNKNOWN", device_id=_UPSTAIRS, rssi=-55),
        _camera("02-00-00-00-00-0B", connection_type="band2_4", device_id=_MAIN, rssi=-67),
        _OFFLINE,
        "bogus",
    ],
}

_NODES: dict[str, JsonValue] = {
    "device_list": [
        {
            "device_id": _MAIN,
            "mac": "AA-BB-CC-00-00-01",
            "nickname": "office",
            "role": "master",
            "device_model": "X50",
            "ip": "192.0.2.1",
        },
        {
            "device_id": _UPSTAIRS,
            "mac": "AA-BB-CC-00-00-02",
            "nickname": "custom",
            "custom_nickname": "VXBzdGFpcnM=",
            "role": "slave",
        },
    ]
}


class _Sender:
    def __init__(self) -> None:
        self.calls: list[tuple[int, Mapping[str, JsonValue] | None]] = []

    def __call__(self, opcode: int, payload: Mapping[str, JsonValue] | None) -> JsonObject:
        self.calls.append((opcode, payload))
        return {0x4012: _CLIENTS, 0x400F: _NODES}.get(opcode, {})


def _service(sender: _Sender) -> AppClientService:
    return AppClientService(sender, clock=lambda: 1765800000.25)


def test_parses_clients_with_serving_node_signal_and_priority() -> None:
    clients = _service(_Sender()).get_clients()
    assert [client.mac for client in clients] == [
        "02:00:00:00:00:0A",
        "02:00:00:00:00:0B",
        "78:4F:43:66:2C:C1",
    ]
    hub = clients[1]
    assert hub.name == "Camera"
    assert hub.online is True
    assert hub.device_id == _MAIN
    assert hub.signal_strength == BandReading(band2_4=-67, band5=0)
    assert hub.link_priority == AppLinkPriority()
    offline = clients[2]
    assert offline.device_id == ""
    assert offline.connection_type == ()
    assert offline.link_priority == AppLinkPriority(band_auto=False, bands=("band5",))


def test_unknown_connection_type_falls_back_to_band_with_signal() -> None:
    unknown, known, offline = _service(_Sender()).get_clients()
    assert unknown.connection_type == ("UNKNOWN",)
    assert unknown.bands == ("band2_4",)
    assert known.bands == ("band2_4",)
    assert offline.bands == ()


def test_unknown_connection_type_without_signal_stays_unknown() -> None:
    client = AppClient.from_api(
        {"mac": "aa-bb-cc-dd-ee-ff", "linked_device_info": {"connection_type": ["UNKNOWN"]}}
    )
    assert client.bands == ("UNKNOWN",)


def test_known_connection_type_is_kept_even_when_signal_disagrees() -> None:
    client = AppClient.from_api(
        {
            "mac": "aa-bb-cc-dd-ee-ff",
            "linked_device_info": {
                "connection_type": ["band5"],
                "signal_strength": _signal(-40, 0),
            },
        }
    )
    assert client.bands == ("band5",)


def test_band_from_signal_picks_strongest_non_zero_band() -> None:
    assert band_from_signal(BandReading(band2_4=-70, band5=-50, band6=0)) == "band5"
    assert band_from_signal(BandReading(band2_4=0, band5=0)) is None
    assert band_from_signal(BandReading()) is None


def test_parses_nodes_and_decodes_custom_nickname() -> None:
    nodes = _service(_Sender()).get_nodes()
    assert nodes == [
        AppNode(
            device_id=_MAIN,
            mac="AA:BB:CC:00:00:01",
            nickname="office",
            role="master",
            device_model="X50",
            ip="192.0.2.1",
        ),
        AppNode(device_id=_UPSTAIRS, mac="AA:BB:CC:00:00:02", nickname="Upstairs", role="slave"),
    ]


def test_missing_lists_parse_as_empty() -> None:
    service = AppClientService(lambda _opcode, _payload: {"client_list": "x"})
    assert service.get_clients() == []
    assert service.get_nodes() == []


def test_link_priority_bean_matches_app() -> None:
    assert build_link_priority(device_id=None, band=None) == {
        "band_auto": True,
        "device_auto": True,
    }
    assert build_link_priority(device_id=_MAIN, band="band5") == {
        "band": ["band5"],
        "band_auto": False,
        "device_auto": False,
        "device_id": _MAIN,
    }


def test_set_link_priority_sends_full_client_bean() -> None:
    sender = _Sender()
    _service(sender).set_link_priority("02:00:00:00:00:0b", device_id=_UPSTAIRS)
    assert [opcode for opcode, _ in sender.calls] == [0x4012, 0x400F, 0x4013]
    assert sender.calls[2][1] == {
        "params": {
            "client_list": [
                {
                    "access_time": 0,
                    "brand": "Aqara",
                    "client_mesh": False,
                    "client_type": "iot_device",
                    "custom_client_type": "IP Camera",
                    "enable_isolation": False,
                    "enable_priority": False,
                    "extra_realtime_status": ["camera_security_local_only_mode"],
                    "first_connected": False,
                    "has_set_client_type": False,
                    "interface": "main",
                    "ip": "192.0.2.6",
                    "link_priority": {
                        "band_auto": True,
                        "device_auto": False,
                        "device_id": _UPSTAIRS,
                    },
                    "linked_device_info": {
                        "connection_type": ["band2_4"],
                        "device_id": _MAIN,
                        "rx_rate_list": _full_signal(band2_4=58),
                        "signal_level": _full_signal(band2_4=3),
                        "signal_strength": _full_signal(band2_4=-67),
                        "tx_rate_list": _full_signal(band2_4=39),
                        "bandwidth": "20",
                        "encryption_mode": "WPA2",
                        "mimo": 1,
                        "wireless_ver": "802.11n",
                    },
                    "mac": "02-00-00-00-00-0B",
                    "name": "Q2FtZXJh",
                    "online": True,
                    "online_time": 1532,
                    "owner_id": "",
                    "remain_time": 0,
                    "space_id": "1",
                    "speed_limit": {
                        "download": {"is_custom": False, "speed": -1},
                        "enable": False,
                        "upload": {"is_custom": False, "speed": -1},
                    },
                    "time_period": 0,
                    "user_set_name_type": False,
                }
            ]
        },
        "config_version": 1765800000250,
    }


def _full_signal(**values: int) -> dict[str, JsonValue]:
    keys = (
        "band2+band5+band6",
        "band2+band5",
        "band2+band6",
        "band2_4",
        "band5+band6",
        "band5",
        "band5_1",
        "band5_2",
        "band6",
        "band6_2",
    )
    return {key: values.get(key, 0) for key in keys}


def test_serialize_client_mirrors_gson_types() -> None:
    bean = serialize_client(
        {
            **_OFFLINE,
            "default_name": "TGFwdG9w",
            "model": 15,
            "online": "true",
            "client_mesh": "false",
            "enable_isolation": 5,
            "brand": {"x": 1},
            "time_period": "bogus",
            "space_id": None,
            "extra_realtime_status": "x",
            "speed_limit": "x",
            "linked_device_info": {
                "connection_type": ["UNKNOWN", "band5"],
                "device_id": True,
                "signal_level": "x",
            },
        },
        {"band_auto": True, "device_auto": True},
    )
    assert bean == {
        "access_time": 1796603253,
        "client_mesh": False,
        "client_type": "pc",
        "default_name": "TGFwdG9w",
        "enable_priority": False,
        "last_online_time": 1796603253,
        "link_priority": {"band_auto": True, "device_auto": True},
        "linked_device_info": {"connection_type": [None, "band5"], "device_id": "true"},
        "mac": "78-4F-43-66-2C-C1",
        "model": "15",
        "name": "TGFwdG9w",
        "online": True,
        "remain_time": 0,
        "space_id": "",
        "user_set_name_type": False,
    }


def test_set_link_priority_to_auto_skips_node_read() -> None:
    sender = _Sender()
    _service(sender).set_link_priority("78-4F-43-66-2C-C1")
    assert [opcode for opcode, _ in sender.calls] == [0x4012, 0x4013]
    payload = sender.calls[1][1]
    assert payload is not None
    params = payload["params"]
    assert isinstance(params, dict)
    assert params["client_list"][0]["link_priority"] == {"band_auto": True, "device_auto": True}


def test_rejects_bad_mac_and_band_before_sending() -> None:
    sender = _Sender()
    with pytest.raises(ValueError, match="six hex octets"):
        _service(sender).set_link_priority("nope")
    with pytest.raises(ValueError, match="band 'band60'"):
        _service(sender).set_link_priority("02-00-00-00-00-0B", band="band60")  # type: ignore[arg-type]
    assert sender.calls == []


def test_rejects_unknown_client_and_node_without_writing() -> None:
    sender = _Sender()
    with pytest.raises(ValueError, match="no client AA:BB:CC:DD:EE:FF"):
        _service(sender).set_link_priority("AA-BB-CC-DD-EE-FF", band="band2_4")
    with pytest.raises(ValueError, match="'nope' is not a node"):
        _service(sender).set_link_priority("02-00-00-00-00-0B", device_id="nope")
    assert all(opcode != 0x4013 for opcode, _ in sender.calls)


def test_tpap_client_exposes_client_service() -> None:
    device = FakeDevice(_EMAIL, _PASSWORD)
    device.handlers[0x4012] = lambda _p: json.dumps({"result": _CLIENTS, "error_code": 0}).encode()
    device.handlers[0x400F] = lambda _p: json.dumps({"result": _NODES, "error_code": 0}).encode()
    device.handlers[0x4013] = lambda _p: b'{"result":{},"error_code":0}'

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
        assert client.clients.get_clients()[0].bands == ("band2_4",)
        assert [node.nickname for node in client.clients.get_nodes()] == ["office", "Upstairs"]
        client.clients.set_link_priority("02-00-00-00-00-0A", device_id=_UPSTAIRS, band="band2_4")
    opcode, body = device.requests[-2]
    assert opcode == 0x4013
    sent = json.loads(body)
    assert sent["params"]["client_list"][0]["link_priority"] == {
        "band": ["band2_4"],
        "band_auto": False,
        "device_auto": False,
        "device_id": _UPSTAIRS,
    }
    assert sent["params"]["client_list"][0]["linked_device_info"]["connection_type"] == [None]
    assert isinstance(sent["config_version"], int)
