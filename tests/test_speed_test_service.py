"""Unit tests for ``SpeedTestService``; requests are recorded, never sent."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tplink_deco_api import DecoError, SpeedTestResult, SpeedTestService

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tplink_deco_api._json import JsonObject, JsonValue

_IDLE: JsonObject = {
    "down_speed": -1,
    "up_speed": -1,
    "last_speed_test_time": 0,
    "ever_tested": False,
    "status": "idle",
}
_RUNNING: JsonObject = {**_IDLE, "status": "running"}
_DONE: JsonObject = {
    "down_speed": "512.5",
    "up_speed": 98,
    "last_speed_test_time": 1765800000,
    "ever_tested": True,
    "status": "idle",
}


class _ScriptedSender:
    def __init__(self, reads: list[JsonObject]) -> None:
        self.calls: list[tuple[str, str, Mapping[str, JsonValue]]] = []
        self._reads = reads

    def __call__(self, path: str, form: str, data: Mapping[str, JsonValue]) -> JsonObject:
        self.calls.append((path, form, data))
        if data["operation"] == "read":
            return self._reads.pop(0)
        return {}

    def operations(self) -> list[JsonValue]:
        return [data["operation"] for _, _, data in self.calls]


class _RecordingSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def test_result_from_idle_payload_has_no_speeds() -> None:
    result = SpeedTestResult.from_api(_IDLE)
    assert result == SpeedTestResult(
        down_speed=None, up_speed=None, last_speed_test_time=0, ever_tested=False, status="idle"
    )
    assert result.is_running is False


def test_result_parses_speeds_and_running_status() -> None:
    assert SpeedTestResult.from_api(_DONE).down_speed == pytest.approx(512.5)
    assert SpeedTestResult.from_api(_RUNNING).is_running is True


def test_get_result_start_and_stop_send_the_documented_operations() -> None:
    sender = _ScriptedSender([_IDLE])
    service = SpeedTestService(sender)
    assert service.get_result().status == "idle"
    service.start()
    service.stop()
    assert sender.calls == [
        ("admin/device", "speedtest", {"operation": "read"}),
        ("admin/device", "speedtest", {"operation": "write"}),
        ("admin/device", "speedtest", {"operation": "stop"}),
    ]


def test_run_polls_until_the_test_stops_running() -> None:
    sender = _ScriptedSender([_IDLE, _RUNNING, _RUNNING, _DONE])
    sleep = _RecordingSleep()
    result = SpeedTestService(sender).run(poll_interval=1.5, sleep=sleep)
    assert result.up_speed == pytest.approx(98.0)
    assert sender.operations() == ["read", "write", "read", "read", "read"]
    assert sleep.calls == [1.5, 1.5, 1.5]


def test_run_accepts_a_new_result_without_seeing_it_running() -> None:
    sender = _ScriptedSender([_IDLE, _DONE])
    result = SpeedTestService(sender).run(sleep=_RecordingSleep())
    assert result.last_speed_test_time == 1765800000


def test_run_ignores_a_stale_idle_result_until_one_arrives() -> None:
    sender = _ScriptedSender([_IDLE, _IDLE, _DONE])
    result = SpeedTestService(sender).run(sleep=_RecordingSleep())
    assert result.ever_tested is True


def test_run_stops_and_raises_on_timeout() -> None:
    sender = _ScriptedSender([_IDLE, _RUNNING, _RUNNING])
    sleep = _RecordingSleep()
    with pytest.raises(DecoError, match="not finished after 4 s"):
        SpeedTestService(sender).run(timeout=4, poll_interval=2, sleep=sleep)
    assert sender.operations() == ["read", "write", "read", "read", "stop"]
    assert sleep.calls == [2, 2]


@pytest.mark.parametrize(("timeout", "poll_interval"), [(0, 1), (10, 0), (-1, 1)])
def test_run_rejects_non_positive_durations_before_sending(
    timeout: float, poll_interval: float
) -> None:
    sender = _ScriptedSender([])
    with pytest.raises(ValueError, match="must be positive"):
        SpeedTestService(sender).run(timeout=timeout, poll_interval=poll_interval)
    assert sender.calls == []
