"""``ChannelService``: parsing the live 0x42F0 reply and building 0x42F1 payloads."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tplink_deco_api import (
    BandChannelSettings,
    ChannelService,
    ChannelSettings,
    ChannelSwitchResult,
    SupportedWidth,
)
from tplink_deco_api.services.channel_service import build_band_payload

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tplink_deco_api._json import JsonObject, JsonValue

# Live reply from a Deco gateway (firmware without luci channel support).
_LIVE = json.loads(
    '{"result":{"band5":{"recommend_bandwidth":160,"bandwidth":160,"configured_bandwidth":160,'
    '"support_bandwidth":[{"bandwidth":80,"support_channel":[36,40,44,48,52,56,60,64]},'
    '{"bandwidth":160,"support_channel":[36,40,44,48,52,56,60,64]}],"notice":false,'
    '"auto_channel":true,"channel":48,"auto_switch":false},"band2_4":{"support_bandwidth":'
    '[{"bandwidth":20,"support_channel":[1,2,3,4,5,6,7,8,9,10,11,12,13]},{"bandwidth":40,'
    '"support_channel":[1,2,3,4,5,6,7,8,9,10,11,12,13]}],"notice":false,"swtich_limit":false,'
    '"bandwidth":40,"configured_bandwidth":40,"channel":3,"auto_bandwidth":true,'
    '"auto_channel":true,"auto_switch":false}},"error_code":0}'
)
_RESULT: JsonObject = _LIVE["result"]


class _Sender:
    def __init__(self, result: JsonObject = _RESULT) -> None:
        self.result = result
        self.calls: list[tuple[int, Mapping[str, JsonValue] | None]] = []

    def __call__(self, opcode: int, payload: Mapping[str, JsonValue] | None) -> JsonObject:
        self.calls.append((opcode, payload))
        if opcode == 0x42F0:
            return self.result
        if opcode == 0x42F1:
            return {"countdown": 30}
        return {"status": "success"}


def _service(sender: _Sender) -> ChannelService:
    return ChannelService(sender, clock=lambda: 1765800000.5)


def _band(name: str, **changes: JsonValue) -> BandChannelSettings:
    settings = ChannelSettings.from_api({**_RESULT, name: {**_RESULT[name], **changes}})
    band = settings.get(name)  # type: ignore[arg-type]
    assert band is not None
    return band


def test_parses_live_reply() -> None:
    settings = _service(_Sender()).get_channel_settings()
    assert settings.band6 is None
    assert [b.band for b in settings.bands] == ["band2_4", "band5"]
    band5 = settings.band5
    assert band5 == BandChannelSettings(
        band="band5",
        channel=48,
        auto_channel=True,
        bandwidth=160,
        auto_bandwidth=None,
        configured_bandwidth=160,
        recommended_bandwidth=160,
        supported_widths=(
            SupportedWidth(80, (36, 40, 44, 48, 52, 56, 60, 64)),
            SupportedWidth(160, (36, 40, 44, 48, 52, 56, 60, 64)),
        ),
        auto_switch=False,
        notice=False,
    )
    band2 = settings.band2_4
    assert band2 is not None
    assert band2.auto_bandwidth is True
    assert band2.supported_bandwidths == (20, 40)
    assert band2.channels_for(40) == tuple(range(1, 14))
    assert band2.channels_for(80) == ()
    assert settings.get("band6_2") is None


def test_set_fixed_channel_sends_app_payload() -> None:
    sender = _Sender()
    result = _service(sender).set_channel_settings("band5", channel=36)
    assert result == ChannelSwitchResult(countdown=30)
    assert sender.calls[0] == (0x42F0, None)
    assert sender.calls[1] == (
        0x42F1,
        {
            "params": {"band5": {"auto_channel": False, "bandwidth": 160, "channel": 36}},
            "config_version": 1765800000500,
        },
    )


def test_set_2g_channel_keeps_auto_bandwidth_flag() -> None:
    payload = build_band_payload(_band("band2_4"), channel=6)
    assert payload == {"auto_bandwidth": True, "auto_channel": False, "bandwidth": 40, "channel": 6}
    assert list(payload) == ["auto_bandwidth", "auto_channel", "bandwidth", "channel"]


def test_set_auto_channel_drops_channel() -> None:
    band = _band("band5", auto_channel=False, channel=44)
    assert build_band_payload(band, channel="auto") == {"auto_channel": True, "bandwidth": 160}


def test_set_width_on_5g() -> None:
    band = _band("band5", auto_channel=False, channel=44)
    assert build_band_payload(band, bandwidth=80) == {
        "auto_channel": False,
        "bandwidth": 80,
        "channel": 44,
    }
    assert build_band_payload(band, bandwidth=160) == {
        "auto_channel": False,
        "bandwidth": 160,
        "channel": 44,
    }


def test_width_change_keeps_auto_channel() -> None:
    assert build_band_payload(_band("band5"), bandwidth=80) == {
        "auto_channel": True,
        "bandwidth": 80,
    }


def test_width_change_falls_back_to_auto_channel_when_unusable() -> None:
    band = _band(
        "band5",
        auto_channel=False,
        channel=149,
        support_bandwidth=[
            {"bandwidth": 80, "support_channel": [36, 149]},
            {"bandwidth": 160, "support_channel": [36]},
        ],
        bandwidth=80,
    )
    assert build_band_payload(band, bandwidth=160) == {"auto_channel": True, "bandwidth": 160}
    assert build_band_payload(band, bandwidth=160, channel=36) == {
        "auto_channel": False,
        "bandwidth": 160,
        "channel": 36,
    }


def test_2g_fixed_width_and_auto_width() -> None:
    fixed = _band("band2_4", auto_bandwidth=False, bandwidth=20, auto_channel=False, channel=6)
    assert build_band_payload(fixed, bandwidth=40) == {
        "auto_bandwidth": False,
        "auto_channel": False,
        "bandwidth": 40,
        "channel": 6,
    }
    assert build_band_payload(fixed, bandwidth="auto") == {
        "auto_bandwidth": True,
        "auto_channel": False,
        "channel": 6,
    }
    auto = _band("band2_4")
    assert build_band_payload(auto, bandwidth="auto") == {
        "auto_bandwidth": True,
        "auto_channel": True,
        "bandwidth": 40,
    }
    assert build_band_payload(auto, bandwidth=40) == {
        "auto_bandwidth": False,
        "auto_channel": True,
        "bandwidth": 40,
    }


def test_backoff_status_is_carried_over() -> None:
    band = _band("band5", usb_channel_backoff_status="plugged_no_backoff")
    assert build_band_payload(band, channel="auto")["usb_channel_backoff_status"] == (
        "plugged_no_backoff"
    )


@pytest.mark.parametrize(
    ("band", "kwargs", "match"),
    [
        ("band5", {}, "pass channel"),
        ("band5", {"channel": 149}, "not usable"),
        ("band5", {"bandwidth": 40}, "not supported"),
        ("band5", {"bandwidth": "auto"}, "automatic width"),
        ("band5", {"channel": 0}, "positive integer"),
        ("band5", {"channel": True}, "positive integer"),
        ("band5", {"bandwidth": "wide"}, "positive integer"),
        ("band2_4", {"channel": 36}, "not usable"),
        ("band6", {"channel": 37}, "does not report"),
    ],
)
def test_validation_errors_send_nothing(
    band: str, kwargs: dict[str, JsonValue], match: str
) -> None:
    sender = _Sender()
    with pytest.raises(ValueError, match=match):
        _service(sender).set_channel_settings(band, **kwargs)  # type: ignore[arg-type]
    assert all(opcode != 0x42F1 for opcode, _ in sender.calls)


def test_channel_without_known_width_is_rejected() -> None:
    band = BandChannelSettings(band="band5", channel=36, auto_channel=False)
    with pytest.raises(ValueError, match="not usable"):
        build_band_payload(band, channel=36)


def test_switch_status() -> None:
    sender = _Sender()
    assert _service(sender).get_switch_status() == "success"
    assert sender.calls == [(0x42F2, None)]


def test_odd_shapes_are_tolerated() -> None:
    settings = ChannelSettings.from_api(
        {"band5": {"support_bandwidth": "x", "auto_bandwidth": 1}, "band6": []}
    )
    assert settings.band5 is not None
    assert settings.band5.supported_widths == ()
    assert settings.band5.auto_bandwidth is None
    assert settings.band6 is None
