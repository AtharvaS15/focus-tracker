"""Two Mac clocks: `now` keeps counting while the Mac sleeps, `awake` does not.
Neither moves when the wall clock is changed."""
import time

from .model import US


def now() -> int:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW) // 1000


def awake() -> int:
    return time.clock_gettime_ns(time.CLOCK_UPTIME_RAW) // 1000


def wall() -> int:
    return int(time.time() * US)
