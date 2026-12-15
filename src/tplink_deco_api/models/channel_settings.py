"""Per-band channel and channel-width settings read over TPAP (opcode ``0x42F0``)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .._json import JsonObject, get_bool, get_int, get_int_tuple, get_object, get_optional_int

type ChannelBandName = Literal["band2_4", "band5", "band5_2", "band6", "band6_2"]

CHANNEL_BAND_NAMES: tuple[ChannelBandName, ...] = (
    "band2_4",
    "band5",
    "band5_2",
    "band6",
    "band6_2",
)


@dataclass(frozen=True)
class SupportedWidth:
    """A channel width the radio supports and the channels usable at that width."""

    bandwidth: int
    channels: tuple[int, ...] = ()

    @classmethod
    def from_api(cls, data: JsonObject) -> SupportedWidth:
        """Build ``SupportedWidth`` from one ``support_bandwidth`` entry."""
        return cls(
            bandwidth=get_int(data, "bandwidth"),
            channels=get_int_tuple(data, "support_channel"),
        )


@dataclass(frozen=True)
class BandChannelSettings:
    """Channel and width state of one radio band.

    ``auto_bandwidth`` is ``None`` on bands where the app offers no automatic
    width (only 2.4 GHz has it). ``channel`` is the channel in use, also when
    ``auto_channel`` is on.
    """

    band: ChannelBandName
    channel: int | None = None
    auto_channel: bool = False
    bandwidth: int | None = None
    auto_bandwidth: bool | None = None
    configured_bandwidth: int | None = None
    recommended_bandwidth: int | None = None
    supported_widths: tuple[SupportedWidth, ...] = ()
    auto_switch: bool | None = None
    notice: bool = False
    usb_channel_backoff_status: str | None = None

    @classmethod
    def from_api(cls, band: ChannelBandName, data: JsonObject) -> BandChannelSettings:
        """Build ``BandChannelSettings`` from one band object of the reply."""
        return cls(
            band=band,
            channel=get_optional_int(data, "channel"),
            auto_channel=get_bool(data, "auto_channel"),
            bandwidth=get_optional_int(data, "bandwidth"),
            auto_bandwidth=_optional_bool(data, "auto_bandwidth"),
            configured_bandwidth=get_optional_int(data, "configured_bandwidth"),
            recommended_bandwidth=get_optional_int(data, "recommend_bandwidth"),
            supported_widths=tuple(
                SupportedWidth.from_api(item) for item in _objects(data, "support_bandwidth")
            ),
            auto_switch=_optional_bool(data, "auto_switch"),
            notice=get_bool(data, "notice"),
            usb_channel_backoff_status=_optional_str(data, "usb_channel_backoff_status"),
        )

    @property
    def supported_bandwidths(self) -> tuple[int, ...]:
        """Return the channel widths (MHz) the band accepts."""
        return tuple(width.bandwidth for width in self.supported_widths)

    def channels_for(self, bandwidth: int) -> tuple[int, ...]:
        """Return the channels usable at ``bandwidth`` MHz, or ``()`` if unsupported."""
        for width in self.supported_widths:
            if width.bandwidth == bandwidth:
                return width.channels
        return ()


@dataclass(frozen=True)
class ChannelSettings:
    """Channel settings of every band the router reported; absent bands are ``None``."""

    band2_4: BandChannelSettings | None = None
    band5: BandChannelSettings | None = None
    band5_2: BandChannelSettings | None = None
    band6: BandChannelSettings | None = None
    band6_2: BandChannelSettings | None = None

    @classmethod
    def from_api(cls, data: JsonObject) -> ChannelSettings:
        """Build ``ChannelSettings`` from the ``result`` of ``BANDWIDTH_SWITCH_INFO_GET``."""
        bands = {
            name: BandChannelSettings.from_api(name, get_object(data, name))
            for name in CHANNEL_BAND_NAMES
            if isinstance(data.get(name), Mapping)
        }
        return cls(
            band2_4=bands.get("band2_4"),
            band5=bands.get("band5"),
            band5_2=bands.get("band5_2"),
            band6=bands.get("band6"),
            band6_2=bands.get("band6_2"),
        )

    @property
    def bands(self) -> tuple[BandChannelSettings, ...]:
        """Return the reported bands in the order 2.4, 5, 5-2, 6, 6-2 GHz."""
        candidates = (self.band2_4, self.band5, self.band5_2, self.band6, self.band6_2)
        return tuple(band for band in candidates if band is not None)

    def get(self, band: ChannelBandName) -> BandChannelSettings | None:
        """Return the settings of ``band``, or ``None`` when the router lacks it."""
        for settings in self.bands:
            if settings.band == band:
                return settings
        return None


def _optional_bool(data: JsonObject, key: str) -> bool | None:
    value = data.get(key)
    return value if isinstance(value, bool) else None


def _optional_str(data: JsonObject, key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _objects(data: JsonObject, key: str) -> tuple[JsonObject, ...]:
    value = data.get(key)
    if not isinstance(value, Sequence) or isinstance(value, str):
        return ()
    return tuple(item for item in value if isinstance(item, Mapping))
