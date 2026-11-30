"""FeedFreeze watchdog: ping on the first stale boundary, re-ping at the
refire interval, ping once on recovery, stay silent in between.

Regression context: the 2026-11-27 freeze kept the imbalance watcher's
stale warning log-only for ~52 hours -- the operator learned about the
silent alert blindness days later, from a missed D H1.
"""

import unittest

from crackedalert.feed_watch import FreezeWatch, describe_duration

HOUR = 3600.0


class DescribeDurationTest(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual(describe_duration(0), "0 min")
        self.assertEqual(describe_duration(3 * 60), "3 min")
        self.assertEqual(describe_duration(45 * 60), "45 min")

    def test_hours_with_minutes(self):
        self.assertEqual(describe_duration(90 * 60), "1h 30m")
        self.assertEqual(describe_duration(2 * HOUR + 5 * 60), "2h 05m")

    def test_long_stretches_lose_minutes(self):
        self.assertEqual(describe_duration(52 * HOUR + 13 * 60), "52h")

    def test_negative_clamps_to_zero(self):
        self.assertEqual(describe_duration(-5), "0 min")


class FreezeWatchTest(unittest.TestCase):
    def test_healthy_feed_is_silent(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        self.assertIsNone(watch.on_boundary(False, 0, now=0.0))
        self.assertIsNone(watch.on_boundary(False, 0, now=HOUR))

    def test_first_stale_sample_pings_immediately(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        event = watch.on_boundary(True, 2700, now=100.0)
        self.assertEqual(event.kind, "frozen")
        self.assertEqual(event.behind_seconds, 2700)

    def test_stale_within_refire_stays_silent(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        watch.on_boundary(True, 60, now=0.0)
        self.assertIsNone(watch.on_boundary(True, 65 * 60, now=5 * HOUR))

    def test_stale_beyond_refire_pings_again(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        watch.on_boundary(True, 60, now=0.0)
        event = watch.on_boundary(True, 45 * HOUR, now=6 * HOUR)
        self.assertEqual(event.kind, "frozen")
        self.assertEqual(event.behind_seconds, 45 * HOUR)

    def test_recovery_after_frozen_stretch(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        watch.on_boundary(True, 60, now=0.0)
        self.assertIsNone(watch.on_boundary(True, 60, now=3 * HOUR))
        event = watch.on_boundary(False, 0, now=52 * HOUR)
        self.assertEqual(event.kind, "recovered")
        self.assertEqual(event.frozen_for_seconds, 52 * HOUR)

    def test_recovery_when_never_frozen_is_silent(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        self.assertIsNone(watch.on_boundary(False, 0, now=10.0))

    def test_new_freeze_after_recovery_pings_immediately(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        watch.on_boundary(True, 60, now=0.0)
        watch.on_boundary(False, 0, now=2 * HOUR)
        event = watch.on_boundary(True, 60, now=3 * HOUR)
        self.assertEqual(event.kind, "frozen")

    def test_exact_refire_boundary_pings(self):
        watch = FreezeWatch(refire_after=6 * HOUR)
        watch.on_boundary(True, 60, now=0.0)
        event = watch.on_boundary(True, 60, now=6 * HOUR)
        self.assertEqual(event.kind, "frozen")


if __name__ == "__main__":
    unittest.main()
