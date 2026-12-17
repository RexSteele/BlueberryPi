"""Checks on the system clock.

A Raspberry Pi has no battery-backed real-time clock: until it syncs over the network it
boots with the time it last shut down (or 1970), and the clock then jumps when NTP syncs.
Log timestamps come from the wall clock, so both cases make a session's times wrong.
"""
from __future__ import annotations

import datetime
import time
from typing import Callable, Optional

# Anything earlier than this cannot be a real current time for this release of BlueberryPi.
EARLIEST_PLAUSIBLE = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
JUMP_THRESHOLD_SECONDS = 60.0


def implausible_clock_warning(now: Optional[float] = None) -> Optional[str]:
    """A warning if the wall clock is obviously wrong (e.g. a Pi that has not synced yet)."""
    now = time.time() if now is None else now
    if now >= EARLIEST_PLAUSIBLE:
        return None
    shown = datetime.datetime.fromtimestamp(max(now, 0), datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return (f"System clock reads {shown}, which can't be right; log timestamps will be wrong. "
            "Wait for network time sync (check with 'timedatectl') or set the clock first.")


class ClockWatch:
    """Detects the wall clock jumping during a session (e.g. NTP syncing after boot).

    The offset between wall-clock and monotonic time is constant unless the clock is set.
    """

    def __init__(self, wall: Callable[[], float] = time.time, monotonic: Callable[[], float] = time.monotonic):
        self._wall = wall
        self._monotonic = monotonic
        self._start_offset = wall() - monotonic()

    def jump(self) -> float:
        """Seconds the wall clock has been moved since the session started (+ forward)."""
        return (self._wall() - self._monotonic()) - self._start_offset

    def warning(self, threshold: float = JUMP_THRESHOLD_SECONDS) -> Optional[str]:
        jump = self.jump()
        if abs(jump) < threshold:
            return None
        direction = "forward" if jump > 0 else "back"
        return (f"System clock jumped {direction} {abs(jump):.0f}s during this session "
                "(network time sync?); timestamps before the jump are off by that much.")
