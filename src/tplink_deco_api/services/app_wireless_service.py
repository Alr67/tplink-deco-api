"""Wi-Fi networks read and switched over TPAP, as the Deco app's Wireless screens do.

Turning the IoT network off mirrors ``WirelessIoTSettingHomeActivity`` →
``viewmodel.a3.D1(false)`` → ``A1``/``z1``: each of ``band2_4``, ``band5_1``
and ``band5_2`` that the router reports gets an object holding only ``iot``,
copied from the current read (``ssid`` and ``password`` stay base64, as on the
wire) with ``enable`` changed. Turning it on sends ``band2_4`` only, as ``A1``
does. Host and guest networks are never part of the payload.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..models import AppWirelessSettings

if TYPE_CHECKING:
    from collections.abc import Callable

    from .._json import JsonObject, JsonValue
    from ._request import OpcodeRequestSender

log: logging.Logger = logging.getLogger("tplink_deco_api.app_wireless")

OPCODE_WIRELESS_SET: int = 0x4008
OPCODE_WIRELESS_GET: int = 0x4009
_IOT_OFF_BANDS: tuple[str, ...] = ("band2_4", "band5_1", "band5_2")
_IOT_ON_BANDS: tuple[str, ...] = ("band2_4",)
_IOT_COPIED_FIELDS: tuple[str, ...] = (
    "enable_wpa3",
    "encryption_mode",
    "need_set_vlan",
    "password",
    "ssid",
    "vlan_id",
)


class AppWirelessService:
    """Reads the Wi-Fi networks of every band and turns the IoT network on or off."""

    def __init__(self, send: OpcodeRequestSender, clock: Callable[[], float] = time.time) -> None:
        self._send = send
        self._clock = clock

    def get_wireless_settings(self) -> AppWirelessSettings:
        """Return the main, guest and IoT network state of every band."""
        return AppWirelessSettings.from_api(self._send(OPCODE_WIRELESS_GET, None))

    def set_iot_network(self, *, enable: bool) -> None:
        """Turn the IoT network on or off, keeping its SSID, password and security.

        The payload is built from a fresh read; the radios restart, so Wi-Fi
        clients may drop briefly.
        """
        params = build_iot_payload(self._send(OPCODE_WIRELESS_GET, None), enable=enable)
        log.debug("Setting IoT network enable=%s on %s", enable, ", ".join(params))
        request: dict[str, JsonValue] = {
            "params": params,
            "config_version": int(self._clock() * 1000),
        }
        self._send(OPCODE_WIRELESS_SET, request)


def build_iot_payload(current: JsonObject, *, enable: bool) -> dict[str, JsonValue]:
    """Return the ``params`` object the app sends to switch the IoT network."""
    bands = _IOT_ON_BANDS if enable else _IOT_OFF_BANDS
    params: dict[str, JsonValue] = {}
    for band in bands:
        band_data = current.get(band)
        if not isinstance(band_data, Mapping):
            continue
        iot_data = band_data.get("iot")
        iot: dict[str, JsonValue] = {"enable": enable}
        if isinstance(iot_data, Mapping):
            iot.update(
                (key, iot_data[key]) for key in _IOT_COPIED_FIELDS if iot_data.get(key) is not None
            )
        params[band] = {"iot": iot}
    if not params:
        message = "Failed to set IoT network: the router reports no 2.4 or 5 GHz band"
        raise ValueError(message)
    return params
