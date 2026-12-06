"""Process clock.

It starts from the operating system wall clock when the module is imported,
then advances with the monotonic performance counter. It therefore never
jumps, even if the system clock is corrected during a recording. All
timestamps exchanged between stations use this clock.
"""
from __future__ import annotations

import time

_WALL_AT_START = time.time()
_PERF_AT_START = time.perf_counter()


def now() -> float:
    """Current time in seconds on the process clock."""
    return _WALL_AT_START + (time.perf_counter() - _PERF_AT_START)


def from_perf(perf_value: float) -> float:
    """Convert a ``time.perf_counter()`` reading to the process clock."""
    return _WALL_AT_START + (perf_value - _PERF_AT_START)
