"""Wi-Fi networks per band as the Deco app reads them over TPAP (opcode ``0x4009``)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from .._json import JsonObject, get_bool, get_object, get_optional_int, get_str
from ._utils import decode_b64

type AppWirelessBandName = Literal["band2_4", "band5_1", "band5_2", "band6", "band6_2", "band60"]

APP_WIRELESS_BAND_NAMES: tuple[AppWirelessBandName, ...] = (
    "band2_4",
    "band5_1",
    "band5_2",
    "band6",
    "band6_2",
    "band60",
)


@dataclass(frozen=True)
class AppIotNetwork:
    """The IoT network of one band; ``ssid`` and ``password`` are decoded from base64."""

    ssid: str
    enable: bool
    encryption_mode: str = ""
    enable_wpa3: bool | None = None
    need_set_vlan: bool | None = None
    vlan_id: int | None = None
    password: str = field(default="", repr=False)

    @classmethod
    def from_api(cls, data: JsonObject) -> AppIotNetwork:
        """Build ``AppIotNetwork`` from a band's ``iot`` object."""
        return cls(
            ssid=decode_b64(get_str(data, "ssid")),
            enable=get_bool(data, "enable"),
            encryption_mode=get_str(data, "encryption_mode"),
            enable_wpa3=_optional_bool(data, "enable_wpa3"),
            need_set_vlan=_optional_bool(data, "need_set_vlan"),
            vlan_id=get_optional_int(data, "vlan_id"),
            password=decode_b64(get_str(data, "password")),
        )


@dataclass(frozen=True)
class AppWirelessBand:
    """Main, guest and IoT network state of one radio band; ``iot`` is ``None`` if absent."""

    band: AppWirelessBandName
    host_ssid: str = ""
    host_enable: bool = False
    guest_enable: bool = False
    iot: AppIotNetwork | None = None

    @classmethod
    def from_api(cls, band: AppWirelessBandName, data: JsonObject) -> AppWirelessBand:
        """Build ``AppWirelessBand`` from one band object of the reply."""
        host = get_object(data, "host")
        iot = data.get("iot")
        return cls(
            band=band,
            host_ssid=decode_b64(get_str(host, "ssid")),
            host_enable=get_bool(host, "enable"),
            guest_enable=get_bool(get_object(data, "guest"), "enable"),
            iot=AppIotNetwork.from_api(iot) if isinstance(iot, Mapping) else None,
        )


@dataclass(frozen=True)
class AppWirelessSettings:
    """Every band the router reported in ``TMP_APPV2_OP_WIRELESS_GET``."""

    bands: tuple[AppWirelessBand, ...] = ()

    @classmethod
    def from_api(cls, data: JsonObject) -> AppWirelessSettings:
        """Build ``AppWirelessSettings`` from the reply's ``result`` object."""
        return cls(
            bands=tuple(
                AppWirelessBand.from_api(name, get_object(data, name))
                for name in APP_WIRELESS_BAND_NAMES
                if isinstance(data.get(name), Mapping)
            )
        )

    @property
    def iot_enabled(self) -> bool:
        """Return ``True`` while the IoT network is on in any band."""
        return any(band.iot is not None and band.iot.enable for band in self.bands)

    def get(self, band: AppWirelessBandName) -> AppWirelessBand | None:
        """Return ``band``, or ``None`` when the router lacks it."""
        for settings in self.bands:
            if settings.band == band:
                return settings
        return None


def _optional_bool(data: JsonObject, key: str) -> bool | None:
    value = data.get(key)
    return value if isinstance(value, bool) else None
