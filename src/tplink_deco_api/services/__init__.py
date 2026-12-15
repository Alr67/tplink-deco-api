"""Services grouped by the router feature they read and change."""

from __future__ import annotations

from .address_reservation_service import AddressReservationService
from .app_client_service import AppClientService, LinkPriorityBand
from .app_wireless_service import AppWirelessService
from .capability_service import CapabilityService
from .channel_service import ChannelService
from .client_service import ClientService
from .device_service import DeviceService
from .network_service import NetworkService
from .speed_test_service import SpeedTestService
from .wireless_service import WirelessService

__all__ = [
    "AddressReservationService",
    "AppClientService",
    "AppWirelessService",
    "CapabilityService",
    "ChannelService",
    "ClientService",
    "DeviceService",
    "LinkPriorityBand",
    "NetworkService",
    "SpeedTestService",
    "WirelessService",
]
