"""Clients as the Deco app reads them over TPAP (opcode ``0x4012``, ``CLIENT_LIST_GET``)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from .._json import JsonObject, get_bool, get_object, get_str, get_str_tuple
from ._utils import decode_b64, normalize_mac
from .band_reading import BandReading

UNKNOWN_CONNECTION_TYPE: str = "UNKNOWN"


@dataclass(frozen=True)
class AppLinkPriority:
    """Which node and band a client is pinned to; ``*_auto`` means the mesh chooses.

    ``bands`` is empty and ``device_id`` is ``None`` while the matching
    ``*_auto`` flag is on. A client the router reports without a
    ``link_priority`` object is fully automatic, as the app assumes.
    """

    band_auto: bool = True
    device_auto: bool = True
    bands: tuple[str, ...] = ()
    device_id: str | None = None

    @classmethod
    def from_api(cls, data: JsonObject) -> AppLinkPriority:
        """Build ``AppLinkPriority`` from a client's ``link_priority`` object."""
        device_id = get_str(data, "device_id")
        return cls(
            band_auto=get_bool(data, "band_auto", default=True),
            device_auto=get_bool(data, "device_auto", default=True),
            bands=get_str_tuple(data, "band"),
            device_id=device_id or None,
        )


@dataclass(frozen=True)
class AppClient:
    """One client of the mesh, with the node serving it and its per-band signal.

    ``connection_type`` is what the router reported; :attr:`bands` resolves
    the firmware's ``"UNKNOWN"`` entry from the per-band signal strength.
    ``device_id`` is the serving node (see :class:`AppNode`) and is empty for
    offline clients.
    """

    mac: str
    name: str
    online: bool
    client_type: str = ""
    ip: str = ""
    device_id: str = ""
    connection_type: tuple[str, ...] = ()
    signal_strength: BandReading = field(default_factory=BandReading)
    link_priority: AppLinkPriority = field(default_factory=AppLinkPriority)

    @classmethod
    def from_api(cls, data: JsonObject) -> AppClient:
        """Build ``AppClient`` from one entry of the reply's ``client_list``."""
        linked = get_object(data, "linked_device_info")
        link_priority = data.get("link_priority")
        return cls(
            mac=normalize_mac(get_str(data, "mac")),
            name=decode_b64(get_str(data, "name")),
            online=get_bool(data, "online"),
            client_type=get_str(data, "client_type"),
            ip=get_str(data, "ip"),
            device_id=get_str(linked, "device_id"),
            connection_type=get_str_tuple(linked, "connection_type"),
            signal_strength=BandReading.from_api(get_object(linked, "signal_strength")),
            link_priority=(
                AppLinkPriority.from_api(link_priority)
                if isinstance(link_priority, Mapping)
                else AppLinkPriority()
            ),
        )

    @property
    def bands(self) -> tuple[str, ...]:
        """Return ``connection_type`` with ``"UNKNOWN"`` replaced by the band carrying signal.

        The band is the one with a non-zero signal strength (the strongest if
        several report one); ``"UNKNOWN"`` stays when no band does.
        """
        if UNKNOWN_CONNECTION_TYPE not in self.connection_type:
            return self.connection_type
        band = band_from_signal(self.signal_strength)
        if band is None:
            return self.connection_type
        return tuple(
            band if entry == UNKNOWN_CONNECTION_TYPE else entry for entry in self.connection_type
        )


def band_from_signal(reading: BandReading) -> str | None:
    """Return the band name with the strongest non-zero signal, or ``None`` when none has one."""
    readings = (
        ("band2_4", reading.band2_4),
        ("band5", reading.band5),
        ("band5_2", reading.band5_2),
        ("band6", reading.band6),
        ("band6_2", reading.band6_2),
    )
    live = [(value, band) for band, value in readings if value]
    if not live:
        return None
    return max(live)[1]
