"""Unit tests for the backhaul and link fields parsed into ``Device``."""

from __future__ import annotations

from tplink_deco_api import BandReading, Device

_WIFI_SATELLITE = {
    "role": "slave",
    "connection_type": ["band2_4", "band5"],
    "signal_strength": {"band5": -51, "band2_4": -37},
    "tx_rate_list": {"band5": "1441", "band2_4": "455"},
    "rx_rate_list": {"band5": "1729", "band2_4": "455"},
    "previous": "AA-BB-CC-00-00-01",
    "parent_device_id": "8019",
    "easymesh_role": "agent",
    "port_count": 3,
    "topology": {"auto": False, "device_id": "8019"},
}

_WIRED_SATELLITE = {
    "role": "slave",
    "connection_type": ["wired"],
    "backhual_speed": "1000",
    "backhual_max_speed": "1000",
    "eth_bkhl_ports": [0],
    "signal_strength": {},
    "tx_rate_list": {"band5": 0, "band2_4": 0},
    "wired_port_list": [{"mac": "16-8B-EB-35-FF-55", "port": "2", "port_speed": "1000"}],
}

_MASTER = {"role": "master", "signal_level": {"band5": "0", "band2_4": "0"}}


def test_wifi_satellite_parses_link_fields() -> None:
    device = Device.from_api(_WIFI_SATELLITE)
    assert device.connection_type == ("band2_4", "band5")
    assert device.is_wired_backhaul is False
    assert device.signal_strength == BandReading(band2_4=-37, band5=-51)
    assert device.tx_rate_list == BandReading(band2_4=455, band5=1441)
    assert device.rx_rate_list == BandReading(band2_4=455, band5=1729)
    assert device.previous == "AA:BB:CC:00:00:01"
    assert device.parent_device_id == "8019"
    assert device.easymesh_role == "agent"
    assert device.port_count == 3
    assert device.backhaul_speed is None
    assert device.eth_bkhl_ports == ()


def test_wired_satellite_reads_misspelled_backhaul_keys() -> None:
    device = Device.from_api(_WIRED_SATELLITE)
    assert device.is_wired_backhaul is True
    assert device.backhaul_speed == 1000
    assert device.backhaul_max_speed == 1000
    assert device.eth_bkhl_ports == (0,)
    assert device.signal_strength == BandReading()
    assert device.tx_rate_list == BandReading(band2_4=0, band5=0)


def test_master_without_backhaul_keys_gets_defaults() -> None:
    device = Device.from_api(_MASTER)
    assert device.connection_type == ()
    assert device.is_wired_backhaul is False
    assert device.backhaul_speed is None
    assert device.backhaul_max_speed is None
    assert device.signal_strength == BandReading()
    assert device.tx_rate_list == BandReading()
    assert device.rx_rate_list == BandReading()
    assert (device.parent_device_id, device.previous, device.easymesh_role) == ("", "", "")
    assert device.port_count is None
    assert device.signal_level.band5 == "0"


def test_band_reading_drops_non_numeric_values() -> None:
    reading = BandReading.from_api(
        {"band2_4": "n/a", "band5": True, "band5_2": 12, "band6": None, "band6_2": [1]}
    )
    assert reading == BandReading(band5_2=12)


def test_eth_bkhl_ports_ignores_non_integers() -> None:
    device = Device.from_api({"eth_bkhl_ports": [1, "2", True, 3]})
    assert device.eth_bkhl_ports == (1, 3)


def test_eth_bkhl_ports_tolerates_a_non_list() -> None:
    assert Device.from_api({"eth_bkhl_ports": "0"}).eth_bkhl_ports == ()
