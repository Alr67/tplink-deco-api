"""Reply to a channel or channel-width change sent over TPAP."""

from __future__ import annotations

from dataclasses import dataclass

from .._json import JsonObject, get_int


@dataclass(frozen=True)
class ChannelSwitchResult:
    """How long the router says the radios need to apply a channel or width change.

    The app waits ``countdown`` seconds plus eight, then polls
    ``get_switch_status()`` until it reports ``"success"`` or ``"fail"``.
    """

    countdown: int = 0

    @classmethod
    def from_api(cls, data: JsonObject) -> ChannelSwitchResult:
        """Build ``ChannelSwitchResult`` from the ``BANDWIDTH_SWITCH_INFO_SET`` result."""
        return cls(countdown=get_int(data, "countdown"))
