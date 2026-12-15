"""State and last result of the gateway's internet speed test."""

from __future__ import annotations

from dataclasses import dataclass

from .._json import JsonObject, get_bool, get_float, get_int, get_str

_RUNNING_STATUSES: frozenset[str] = frozenset({"running", "testing", "start", "starting"})


@dataclass(frozen=True)
class SpeedTestResult:
    """Speed-test state read from ``admin/device?form=speedtest``.

    ``down_speed`` and ``up_speed`` are ``None`` while the router reports no
    result (it sends ``-1``); the unit is whatever the firmware reports.
    """

    down_speed: float | None
    up_speed: float | None
    last_speed_test_time: int
    ever_tested: bool
    status: str

    @property
    def is_running(self) -> bool:
        """Return ``True`` while the router reports a test in progress."""
        return self.status.lower() in _RUNNING_STATUSES

    @classmethod
    def from_api(cls, data: JsonObject) -> SpeedTestResult:
        """Build ``SpeedTestResult`` from a ``speedtest`` read result."""
        return cls(
            down_speed=_speed(data, "down_speed"),
            up_speed=_speed(data, "up_speed"),
            last_speed_test_time=get_int(data, "last_speed_test_time"),
            ever_tested=get_bool(data, "ever_tested"),
            status=get_str(data, "status"),
        )


def _speed(data: JsonObject, key: str) -> float | None:
    value = get_float(data, key, -1.0)
    return None if value < 0 else value
