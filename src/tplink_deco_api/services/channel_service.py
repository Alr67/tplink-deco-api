"""Wi-Fi channel and channel width per band, read and written over TPAP.

The payloads mirror the Deco Android app (``ChannelWidthSwitchActivity`` /
``ChannelSwitchActivity`` and ``viewmodel.q.A``): the band object carries only
``auto_bandwidth``, ``auto_channel``, ``bandwidth``, ``channel`` and
``usb_channel_backoff_status``, nulls are dropped, and the bean is wrapped as
``{"params": {...}, "config_version": <epoch ms>}`` like every ``AppRequest``.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Literal

from .._json import get_str
from ..models import ChannelSettings, ChannelSwitchResult

if TYPE_CHECKING:
    from collections.abc import Callable

    from .._json import JsonValue
    from ..models import BandChannelSettings, ChannelBandName
    from ._request import OpcodeRequestSender

log: logging.Logger = logging.getLogger("tplink_deco_api.channels")

OPCODE_BANDWIDTH_SWITCH_INFO_GET: int = 0x42F0
OPCODE_BANDWIDTH_SWITCH_INFO_SET: int = 0x42F1
OPCODE_BANDWIDTH_SWITCH_RESULT_GET: int = 0x42F2
_AUTO_BANDWIDTH_BAND: ChannelBandName = "band2_4"

type ChannelChoice = int | Literal["auto"]


class ChannelService:
    """Reads and changes the channel and channel width of each radio band."""

    def __init__(self, send: OpcodeRequestSender, clock: Callable[[], float] = time.time) -> None:
        self._send = send
        self._clock = clock

    def get_channel_settings(self) -> ChannelSettings:
        """Return channel, width and the supported channels per width for every band."""
        return ChannelSettings.from_api(self._send(OPCODE_BANDWIDTH_SWITCH_INFO_GET, None))

    def set_channel_settings(
        self,
        band: ChannelBandName,
        *,
        channel: ChannelChoice | None = None,
        bandwidth: ChannelChoice | None = None,
    ) -> ChannelSwitchResult:
        """Change ``band``'s channel and/or width, validated against a fresh read.

        ``"auto"`` turns automatic selection on; ``None`` keeps the current
        value. Automatic width is only offered on ``band2_4``. When only the
        width changes and the fixed channel is not usable at the new width, the
        band falls back to automatic channel, as the app does. The radios
        restart: Wi-Fi clients drop for about ``countdown`` seconds.
        """
        if channel is None and bandwidth is None:
            message = "Failed to set channel settings: pass channel and/or bandwidth"
            raise ValueError(message)
        _require_choice("channel", channel)
        _require_choice("bandwidth", bandwidth)
        current = self.get_channel_settings().get(band)
        if current is None:
            message = f"Failed to set channel settings: the router does not report {band!r}"
            raise ValueError(message)
        band_payload = build_band_payload(current, channel=channel, bandwidth=bandwidth)
        log.debug("Setting %s channel settings: %s", band, band_payload)
        request: dict[str, JsonValue] = {
            "params": {band: band_payload},
            "config_version": int(self._clock() * 1000),
        }
        return ChannelSwitchResult.from_api(self._send(OPCODE_BANDWIDTH_SWITCH_INFO_SET, request))

    def get_switch_status(self) -> str:
        """Return the outcome of the last change: ``"success"``, ``"fail"`` or still pending.

        The app starts polling this ``countdown + 8`` seconds after a change and
        retries for up to three minutes; reading it is optional.
        """
        return get_str(self._send(OPCODE_BANDWIDTH_SWITCH_RESULT_GET, None), "status")


def build_band_payload(
    current: BandChannelSettings,
    *,
    channel: ChannelChoice | None = None,
    bandwidth: ChannelChoice | None = None,
) -> dict[str, JsonValue]:
    """Return the band object the app would send for this change, in Gson field order."""
    auto_bandwidth, width, auto_channel, fixed_channel = _apply_bandwidth(current, bandwidth)
    if channel == "auto":
        auto_channel, fixed_channel = True, None
    elif channel is not None:
        _require_usable_channel(current, channel, width)
        auto_channel, fixed_channel = False, channel
    fields: tuple[tuple[str, JsonValue], ...] = (
        ("auto_bandwidth", auto_bandwidth),
        ("auto_channel", auto_channel),
        ("bandwidth", width),
        ("channel", None if auto_channel else fixed_channel),
        ("usb_channel_backoff_status", current.usb_channel_backoff_status),
    )
    return {key: value for key, value in fields if value is not None}


def _apply_bandwidth(
    current: BandChannelSettings, bandwidth: ChannelChoice | None
) -> tuple[bool | None, int | None, bool, int | None]:
    """Return ``(auto_bandwidth, bandwidth, auto_channel, channel)`` after a width choice."""
    unchanged = (current.auto_bandwidth, current.bandwidth, current.auto_channel, current.channel)
    if bandwidth is None:
        return unchanged
    if bandwidth == "auto":
        if current.band != _AUTO_BANDWIDTH_BAND:
            message = (
                f"Failed to set channel width: automatic width is not offered on {current.band}"
            )
            raise ValueError(message)
        if current.auto_bandwidth is True:
            return unchanged
        return (True, None, *_keep_or_auto(current, current.bandwidth))
    if bandwidth not in current.supported_bandwidths:
        message = (
            f"Failed to set channel width: {bandwidth} MHz is not supported on "
            f"{current.band} (supported: {current.supported_bandwidths})"
        )
        raise ValueError(message)
    auto_bandwidth = False if current.band == _AUTO_BANDWIDTH_BAND else None
    if bandwidth == current.bandwidth:
        return (auto_bandwidth, *unchanged[1:])
    return (auto_bandwidth, bandwidth, *_keep_or_auto(current, bandwidth))


def _require_usable_channel(current: BandChannelSettings, channel: int, width: int | None) -> None:
    target_width = width if width is not None else current.bandwidth
    allowed = current.channels_for(target_width) if target_width is not None else ()
    if channel not in allowed:
        message = (
            f"Failed to set channel: {channel} is not usable on {current.band} at "
            f"{target_width} MHz (allowed: {allowed})"
        )
        raise ValueError(message)


def _keep_or_auto(current: BandChannelSettings, width: int | None) -> tuple[bool, int | None]:
    if current.auto_channel:
        return True, None
    if width is not None and current.channel in current.channels_for(width):
        return False, current.channel
    log.warning(
        "Channel %s is not usable on %s at %s MHz; switching to automatic channel",
        current.channel,
        current.band,
        width,
    )
    return True, None


def _require_choice(name: str, value: ChannelChoice | None) -> None:
    if value is None or value == "auto":
        return
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        message = f"Failed to set {name}: {value!r} is not a positive integer or 'auto'"
        raise ValueError(message)
