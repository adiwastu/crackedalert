"""Gateway candle-feed freeze watchdog.

The 2026-11-27 incident: the demo gateway kept answering trendbar polls
for ~52 hours with a frozen newest bar while spot ticks kept flowing --
every skipped boundary was only a log line, and every gap and candle
alert was silently blind the whole time. This watch turns a stale
sample into operator pings: one at the first skipped boundary, a re-ping
every `refire_after` seconds while it lasts, and one recovery ping with
the outage length.

Pure state machine, no I/O -- main.py drives it once per hourly
imbalance check and owns the notification side.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class FreezeEvent:
    kind: str                    # "frozen" | "recovered"
    behind_seconds: int = 0      # frozen: how far the newest bar lags
    frozen_for_seconds: int = 0  # recovered: how long the stretch lasted


def describe_duration(seconds: int) -> str:
    """Compact human duration for alert text: '45 min', '2h 05m', '52h'."""
    if seconds < 0:
        seconds = 0
    minutes = int(seconds // 60)
    if minutes < 60:
        return "%d min" % minutes
    hours = minutes // 60
    rem = minutes % 60
    if hours < 10:
        return "%dh %02dm" % (hours, rem)
    return "%dh" % hours


class FreezeWatch:
    """Boundary-driven staleness state machine (call once per check)."""

    def __init__(self, refire_after: float = 6 * 3600.0):
        self._refire = refire_after
        self._stale_since: Optional[float] = None
        self._last_ping = float("-inf")

    def on_boundary(self, stale: bool, behind_seconds: int,
                    now: float) -> Optional[FreezeEvent]:
        """Feed one boundary evaluation. Returns an event when the
        operator should be pinged, None to stay quiet."""
        if stale:
            if self._stale_since is None:
                # First stale sample of a stretch: ping right away.
                self._stale_since = now
                self._last_ping = now
                return FreezeEvent("frozen", behind_seconds=behind_seconds)
            if now - self._last_ping >= self._refire:
                # Still frozen after refire_after: remind, don't spam.
                self._last_ping = now
                return FreezeEvent("frozen", behind_seconds=behind_seconds)
            return None
        if self._stale_since is None:
            return None
        # Fresh data after a frozen stretch: tell the operator how long
        # it lasted, then re-arm for the next freeze.
        duration = int(now - self._stale_since)
        self._stale_since = None
        self._last_ping = float("-inf")
        return FreezeEvent("recovered", frozen_for_seconds=duration)
