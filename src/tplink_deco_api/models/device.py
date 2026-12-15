"""Deco mesh node (router unit)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .._json import (
    JsonObject,
    get_bool,
    get_int,
    get_int_tuple,
    get_object,
    get_optional_int,
    get_str,
    get_str_tuple,
)
from ._utils import decode_b64, normalize_mac
from .band_reading import BandReading
from .signal_level import SignalLevel


@dataclass(frozen=True)
class Device:
    """One Deco mesh node (gateway, satellite, …).

    The backhaul fields default to empty or ``None``: the gateway and older
    firmware do not send them.
    """

    mac: str
    device_ip: str
    device_model: str
    device_type: str
    role: str
    nickname: str
    custom_nickname: str
    hardware_ver: str
    software_ver: str
    oem_id: str
    hw_id: str
    bssid_2g: str
    bssid_5g: str
    bssid_sta_2g: str
    bssid_sta_5g: str
    inet_status: str
    inet_error_msg: str
    group_status: str
    signal_level: SignalLevel
    product_level: int
    set_gateway_support: bool
    support_plc: bool
    oversized_firmware: bool
    nand_flash: bool
    connection_type: tuple[str, ...] = ()
    backhaul_speed: int | None = None
    backhaul_max_speed: int | None = None
    signal_strength: BandReading = field(default_factory=BandReading)
    tx_rate_list: BandReading = field(default_factory=BandReading)
    rx_rate_list: BandReading = field(default_factory=BandReading)
    parent_device_id: str = ""
    previous: str = ""
    easymesh_role: str = ""
    port_count: int | None = None
    eth_bkhl_ports: tuple[int, ...] = ()

    @property
    def is_wired_backhaul(self) -> bool:
        """Return ``True`` when this satellite reaches its parent over Ethernet."""
        return "wired" in self.connection_type

    @classmethod
    def from_api(cls, data: JsonObject) -> Device:
        """Build ``Device`` from a router payload."""
        return cls(
            mac=normalize_mac(get_str(data, "mac")),
            device_ip=get_str(data, "device_ip"),
            device_model=get_str(data, "device_model"),
            device_type=get_str(data, "device_type"),
            role=get_str(data, "role"),
            nickname=get_str(data, "nickname"),
            custom_nickname=decode_b64(get_str(data, "custom_nickname")),
            hardware_ver=get_str(data, "hardware_ver"),
            software_ver=get_str(data, "software_ver"),
            oem_id=get_str(data, "oem_id"),
            hw_id=get_str(data, "hw_id"),
            bssid_2g=normalize_mac(get_str(data, "bssid_2g")),
            bssid_5g=normalize_mac(get_str(data, "bssid_5g")),
            bssid_sta_2g=normalize_mac(get_str(data, "bssid_sta_2g")),
            bssid_sta_5g=normalize_mac(get_str(data, "bssid_sta_5g")),
            inet_status=get_str(data, "inet_status"),
            inet_error_msg=get_str(data, "inet_error_msg"),
            group_status=get_str(data, "group_status"),
            signal_level=SignalLevel.from_api(get_object(data, "signal_level")),
            product_level=get_int(data, "product_level"),
            set_gateway_support=get_bool(data, "set_gateway_support"),
            support_plc=get_bool(data, "support_plc"),
            oversized_firmware=get_bool(data, "oversized_firmware"),
            nand_flash=get_bool(data, "nand_flash"),
            connection_type=get_str_tuple(data, "connection_type"),
            # The firmware spells these keys "backhual".
            backhaul_speed=get_optional_int(data, "backhual_speed"),
            backhaul_max_speed=get_optional_int(data, "backhual_max_speed"),
            signal_strength=BandReading.from_api(get_object(data, "signal_strength")),
            tx_rate_list=BandReading.from_api(get_object(data, "tx_rate_list")),
            rx_rate_list=BandReading.from_api(get_object(data, "rx_rate_list")),
            parent_device_id=get_str(data, "parent_device_id"),
            previous=normalize_mac(get_str(data, "previous")),
            easymesh_role=get_str(data, "easymesh_role"),
            port_count=get_optional_int(data, "port_count"),
            eth_bkhl_ports=get_int_tuple(data, "eth_bkhl_ports"),
        )
