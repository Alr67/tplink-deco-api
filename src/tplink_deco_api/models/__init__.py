"""Public dataclasses returned by the SDK."""

from __future__ import annotations

from .address_reservation import AddressReservation, AddressReservationTable
from .app_client import AppClient, AppLinkPriority
from .app_node import AppNode
from .app_wireless_settings import (
    AppIotNetwork,
    AppWirelessBand,
    AppWirelessBandName,
    AppWirelessSettings,
)
from .band_reading import BandReading
from .blocked_client import BlockedClient
from .channel_settings import BandChannelSettings, ChannelBandName, ChannelSettings, SupportedWidth
from .channel_switch_result import ChannelSwitchResult
from .client_device import ClientDevice
from .device import Device
from .device_mode import DeviceMode
from .dsl_status import DslStatus
from .endpoint_capability import CapabilityStatus, EndpointCapability
from .internet_status import InternetStatus, IpStatus
from .lan_ip import LanIp
from .log_type import LogType
from .login_result import LoginResult
from .mobile_status import MobileStatus
from .network_totals import NetworkTotals
from .performance import Performance
from .signal_level import SignalLevel
from .speed_test_result import SpeedTestResult
from .system_log_page import SystemLogEntry, SystemLogPage
from .time_settings import TimeSettings
from .wan_info import IpInfo, LanDetails, WanDetails, WanInfo
from .wireless_bridge import WirelessBridge
from .wireless_power import WirelessPower
from .wlan_config import (
    IotHost,
    MloHost,
    WlanBackhaul,
    WlanBand,
    WlanBandName,
    WlanConfig,
    WlanGuest,
    WlanHost,
)

__all__ = [
    "AddressReservation",
    "AddressReservationTable",
    "AppClient",
    "AppIotNetwork",
    "AppLinkPriority",
    "AppNode",
    "AppWirelessBand",
    "AppWirelessBandName",
    "AppWirelessSettings",
    "BandChannelSettings",
    "BandReading",
    "BlockedClient",
    "CapabilityStatus",
    "ChannelBandName",
    "ChannelSettings",
    "ChannelSwitchResult",
    "ClientDevice",
    "Device",
    "DeviceMode",
    "DslStatus",
    "EndpointCapability",
    "InternetStatus",
    "IotHost",
    "IpInfo",
    "IpStatus",
    "LanDetails",
    "LanIp",
    "LogType",
    "LoginResult",
    "MloHost",
    "MobileStatus",
    "NetworkTotals",
    "Performance",
    "SignalLevel",
    "SpeedTestResult",
    "SupportedWidth",
    "SystemLogEntry",
    "SystemLogPage",
    "TimeSettings",
    "WanDetails",
    "WanInfo",
    "WirelessBridge",
    "WirelessPower",
    "WlanBackhaul",
    "WlanBand",
    "WlanBandName",
    "WlanConfig",
    "WlanGuest",
    "WlanHost",
]
