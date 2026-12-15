"""Internet speed test run by the gateway."""

from __future__ import annotations

import logging
import math
import time
from typing import TYPE_CHECKING

from ..exceptions import DecoError
from ..models import SpeedTestResult

if TYPE_CHECKING:
    from collections.abc import Callable

    from ._request import RequestSender

log: logging.Logger = logging.getLogger("tplink_deco_api.speed_test")

_PATH = "admin/device"
_FORM = "speedtest"


class SpeedTestService:
    """Starts, reads and stops the gateway's internet speed test."""

    def __init__(self, send: RequestSender) -> None:
        self._send = send

    def get_result(self) -> SpeedTestResult:
        """Return the test status and the most recent result."""
        return SpeedTestResult.from_api(self._send(_PATH, _FORM, {"operation": "read"}))

    def start(self) -> None:
        """Start a speed test; poll :meth:`get_result` to follow it."""
        self._send(_PATH, _FORM, {"operation": "write"})

    def stop(self) -> None:
        """Abort a running speed test."""
        self._send(_PATH, _FORM, {"operation": "stop"})

    def run(
        self,
        *,
        timeout: float = 120.0,
        poll_interval: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> SpeedTestResult:
        """Start a speed test and poll until it finishes, then return the result.

        A run counts as finished once the router has reported it running, or
        once ``last_speed_test_time`` moves past the value read before the
        start. ``timeout`` is the total time spent sleeping between polls; when
        it runs out the test is stopped and :class:`~tplink_deco_api.DecoError`
        is raised.
        """
        if timeout <= 0 or poll_interval <= 0:
            message = "Failed to run speed test: timeout and poll_interval must be positive"
            raise ValueError(message)
        baseline = self.get_result().last_speed_test_time
        self.start()
        seen_running = False
        for _ in range(math.ceil(timeout / poll_interval)):
            sleep(poll_interval)
            result = self.get_result()
            if result.is_running:
                seen_running = True
                continue
            if seen_running or result.last_speed_test_time != baseline:
                return result
        log.warning("Speed test still running after %.0f s, stopping it", timeout)
        self.stop()
        message = f"Failed to run speed test: not finished after {timeout:g} s"
        raise DecoError(message)
