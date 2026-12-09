"""Golden tests pinning the risk.plan_market / plan_pending math.

Values hand-computed from the documented rules (widen adds a fixed 1.00
price unit and is AUTOMATIC: it fires when |entry - original SL| <= 3.5,
risk.AUTO_WIDEN_MAX_DIST; RR anchors to the real fill distance). Lots
floor to the volume step rather than rounding half up.
"""

import unittest

from crackedalert import risk


class ShouldWiden(unittest.TestCase):
    def test_tight_stop_widens(self):
        self.assertTrue(risk.should_widen(2450.0, 2447.5))   # 2.5

    def test_wide_stop_does_not(self):
        self.assertFalse(risk.should_widen(2450.0, 2440.0))  # 10.0

    def test_exact_boundary_widens(self):
        self.assertTrue(risk.should_widen(2450.0, 2446.5))   # 3.5

    def test_just_above_boundary_does_not(self):
        self.assertFalse(risk.should_widen(2450.0, 2446.4))  # 3.6


class MarketOrders(unittest.TestCase):
    def test_buy_uses_ask_and_auto_widens_when_tight(self):
        # bid/ask 2449.8/2450.0 -> mid 2449.9; SL below mid -> BUY at ask.
        # |2450.0 - 2447.5| = 2.5 <= 3.5 -> widened by 1.00.
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2447.5,
                             rr=2, risk_pct=0.5, balance=10000)
        self.assertEqual(p.direction, risk.BUY)
        self.assertEqual(p.order_kind, risk.MARKET)
        self.assertEqual(p.entry_ref, 2450.0)
        self.assertIsNone(p.placement_price)
        self.assertAlmostEqual(p.sl, 2446.5)          # widened by 1.00
        self.assertAlmostEqual(p.dist, 3.5)
        self.assertAlmostEqual(p.tp, 2457.0)          # 2450 + 3.5*2
        self.assertAlmostEqual(p.risk_usd, 50.0)      # 10000 * 0.5%
        # raw 50/(3.5*100)=0.1428 -> floor to 0.14
        self.assertAlmostEqual(p.lots, 0.14)
        self.assertEqual(p.widen_label, " (tambah 10 pips)")

    def test_sell_uses_bid_and_auto_widens_when_tight(self):
        # SL 2451.5 above mid 2449.9 -> SELL at bid 2449.8.
        # |2449.8 - 2451.5| = 1.7 <= 3.5 -> widened upward by 1.00.
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2451.5,
                             rr=2, risk_pct=0.5, balance=10000)
        self.assertEqual(p.direction, risk.SELL)
        self.assertEqual(p.entry_ref, 2449.8)
        self.assertAlmostEqual(p.sl, 2452.5)          # widened upward
        self.assertAlmostEqual(p.dist, 2.7)
        self.assertAlmostEqual(p.tp, 2444.4)          # 2449.8 - 2.7*2
        self.assertAlmostEqual(p.lots, 0.18)          # 50/270 -> floor

    def test_wide_stop_does_not_widen(self):
        # |2450.0 - 2440.0| = 10 > 3.5 -> no widen, empty label.
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2440.0,
                             rr=1, risk_pct=1, balance=5000)
        self.assertAlmostEqual(p.sl, 2440.0)
        self.assertEqual(p.widen_label, "")

    def test_widen_boundary_exact_3_5(self):
        # |2450.0 - 2446.5| = 3.5: "smaller or equal" widens.
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2446.5,
                             rr=1, risk_pct=1, balance=10000)
        self.assertAlmostEqual(p.sl, 2445.5)
        self.assertNotEqual(p.widen_label, "")

    def test_just_above_boundary_does_not_widen(self):
        # |2450.0 - 2446.4| = 3.6: outside the rule, stop untouched.
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2446.4,
                             rr=1, risk_pct=1, balance=10000)
        self.assertAlmostEqual(p.sl, 2446.4)
        self.assertEqual(p.widen_label, "")


class PendingOrders(unittest.TestCase):
    BID, ASK = 2449.8, 2450.0   # spread 0.2

    def test_buy_below_market_is_limit_offset_up(self):
        # |2400 - 2395| = 5 > 3.5 -> no widen.
        p = risk.plan_pending(self.BID, self.ASK, entry=2400.0, sl=2395.0,
                              rr=3, risk_pct=1, balance=10000)
        self.assertEqual(p.direction, risk.BUY)
        self.assertEqual(p.order_kind, risk.LIMIT)
        self.assertAlmostEqual(p.placement_price, 2400.2)   # entry + spread
        self.assertAlmostEqual(p.entry_ref, 2400.0)          # raw entry kept
        self.assertAlmostEqual(p.dist, 5.2)                 # fill 2400.2 - sl
        self.assertAlmostEqual(p.tp, 2415.8)                # 2400.2 + 5.2*3
        self.assertAlmostEqual(p.lots, 0.19)                # 100/(5.2*100)

    def test_pending_buy_tp_based_on_placement(self):
        # RR applies to the real distance from the actual fill (placement)
        # to SL, not the raw entry. spread 0.2 -> fill 2400.2, real risk 5.2.
        p = risk.plan_pending(self.BID, self.ASK, entry=2400.0, sl=2395.0,
                              rr=3, risk_pct=1, balance=10000)
        placement = p.placement_price
        self.assertAlmostEqual(placement, 2400.2)
        self.assertAlmostEqual(p.dist, placement - p.sl)
        self.assertAlmostEqual(p.tp, placement + (placement - p.sl) * 3)

    def test_pending_auto_widen_when_tight(self):
        # |2400 - 2398| = 2 <= 3.5 -> widened by 1.00; the rest of the
        # math anchors to the widened SL at the placement fill.
        p = risk.plan_pending(self.BID, self.ASK, entry=2400.0, sl=2398.0,
                              rr=3, risk_pct=1, balance=10000)
        self.assertAlmostEqual(p.sl, 2397.0)                # widened
        self.assertNotEqual(p.widen_label, "")
        self.assertAlmostEqual(p.placement_price, 2400.2)
        self.assertAlmostEqual(p.dist, 3.2)                 # 2400.2 - 2397
        self.assertAlmostEqual(p.tp, 2409.8)                # 2400.2 + 3.2*3
        self.assertAlmostEqual(p.lots, 0.31)                # 100/320 floor

    def test_pending_widen_rule_keys_on_entry_not_fill(self):
        # The rule compares the RAW entry (2400 - 2396.6 = 3.4 <= 3.5),
        # not the spread-offset fill (2400.2 - 2396.6 = 3.6 > 3.5): it
        # widens even though the fill distance would say no.
        p = risk.plan_pending(self.BID, self.ASK, entry=2400.0, sl=2396.6,
                              rr=1, risk_pct=1, balance=10000)
        self.assertAlmostEqual(p.sl, 2395.6)                # widened
        self.assertAlmostEqual(p.dist, 4.6)                 # 2400.2 - 2395.6

    def test_buy_above_market_is_stop(self):
        p = risk.plan_pending(self.BID, self.ASK, entry=2500.0, sl=2490.0,
                              rr=2, risk_pct=1, balance=10000)
        self.assertEqual(p.direction, risk.BUY)
        self.assertEqual(p.order_kind, risk.STOP)
        self.assertAlmostEqual(p.placement_price, 2500.2)

    def test_sell_above_market_is_limit_offset_down(self):
        p = risk.plan_pending(self.BID, self.ASK, entry=2500.0, sl=2510.0,
                              rr=1, risk_pct=1, balance=10000)
        self.assertEqual(p.direction, risk.SELL)
        self.assertEqual(p.order_kind, risk.LIMIT)
        self.assertAlmostEqual(p.placement_price, 2499.8)   # entry - spread
        self.assertAlmostEqual(p.dist, 10.2)                # sl - fill 2499.8
        self.assertAlmostEqual(p.tp, 2489.6)                # 2499.8 - 10.2*1
        self.assertAlmostEqual(p.lots, 0.09)                # 100/(10.2*100)

    def test_sell_below_market_is_stop(self):
        p = risk.plan_pending(self.BID, self.ASK, entry=2400.0, sl=2410.0,
                              rr=2, risk_pct=1, balance=10000)
        self.assertEqual(p.direction, risk.SELL)
        self.assertEqual(p.order_kind, risk.STOP)
        self.assertAlmostEqual(p.placement_price, 2399.8)


class LotEdgeCases(unittest.TestCase):
    def test_minimum_lot_not_clamped(self):
        # 100 * 0.1% = 0.1 usd risk, dist 10 -> raw 0.0001. Floored to the
        # 0.01 step this becomes 0.0 (not clamped up to 0.01). trading.py
        # rejects sub-minimum sizes instead of clamping.
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2440.0,
                             rr=1, risk_pct=0.1, balance=100)
        self.assertEqual(p.lots, 0.0)

    def test_sl_at_price_auto_widens_no_zero_dist(self):
        # SL == price used to give dist 0 (zero lots). The auto-widen rule
        # fires on |0| <= 3.5 first, so the tightest possible stop now has
        # a 1.00 distance and valid lots instead.
        p = risk.plan_market(bid=2450.0, ask=2450.0, sl=2450.0,
                             rr=1, risk_pct=1, balance=10000)
        self.assertAlmostEqual(p.dist, 1.0)          # widened SL 2451
        self.assertAlmostEqual(p.lots, 1.0)          # 100/(1*100)

    def test_floor_never_exceeds_risk(self):
        # raw 0.0454 lots: bash printf -> 0.05 (over-risk); we floor to 0.04
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2439.0,
                             rr=2, risk_pct=0.5, balance=10000)
        risk_at_sl = p.lots * p.dist * 100
        self.assertLessEqual(risk_at_sl, p.risk_usd + 1e-9)


class SmartSL(unittest.TestCase):
    """Soft candle-close stop level (v2.0.32): the broker-side stop stays
    at the (auto-widen-adjusted) SL; lots anchored to it; risk at the
    smart level = risk_pct * smart_dist/dist (informational)."""

    def test_pending_buy_smart_stop_exact_and_risk_scaled(self):
        # entry dist |2400-2395| = 5 -> no widen. fill 2400.2, sl 2395
        # (dist 5.2), smart 2398.5 -> smart_dist 1.7
        p = risk.plan_pending(2449.8, 2450.0, entry=2400.0, sl=2395.0,
                              rr=3, risk_pct=1, balance=10000,
                              smart_sl=2398.5)
        self.assertAlmostEqual(p.sl, 2395.0)          # original SL untouched
        self.assertAlmostEqual(p.dist, 5.2)           # original SL distance
        # lots anchored to the ORIGINAL SL distance (== no-mult x1 sizing)
        p_plain = risk.plan_pending(2449.8, 2450.0, entry=2400.0, sl=2395.0,
                                    rr=3, risk_pct=1,
                                    balance=10000)
        self.assertAlmostEqual(p.lots, p_plain.lots)
        self.assertAlmostEqual(p.lots, 0.19)
        # risk at the smart stop = 1% * 1.7/5.2
        self.assertAlmostEqual(p.smart_risk_pct, 1 * (1.7 / 5.2))
        # TP still anchored to the original SL distance * RR
        self.assertAlmostEqual(p.tp, 2400.2 + 5.2 * 3)

    def test_pending_sell_smart_stop(self):
        # entry 2500, sl 2510, spread 0.2 -> fill 2499.8 (sell below), so
        # original dist = |2499.8 - 2510| = 10.2; smart 2505 -> smart_dist 5.2
        p = risk.plan_pending(2449.8, 2450.0, entry=2500.0, sl=2510.0,
                              rr=1, risk_pct=2, balance=10000,
                              smart_sl=2505.0)
        self.assertAlmostEqual(p.sl, 2510.0)          # original SL untouched
        smart_dist = abs(2499.8 - 2505.0)
        orig_dist = abs(2499.8 - 2510.0)
        self.assertAlmostEqual(p.smart_risk_pct, 2 * (smart_dist / orig_dist))

    def test_market_buy_smart_stop_uses_ask(self):
        # bid/ask 2449.8/2450.0, SL 2440 -> fill 2450 (ask), smart 2445
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2440.0,
                             rr=2, risk_pct=0.5, balance=10000,
                             smart_sl=2445.0)
        self.assertEqual(p.direction, risk.BUY)
        self.assertAlmostEqual(p.entry_ref, 2450.0)
        self.assertAlmostEqual(p.sl, 2440.0)          # original SL untouched
        self.assertAlmostEqual(p.dist, 10.0)
        self.assertAlmostEqual(p.smart_risk_pct, 0.5 * (2450.0 - 2445.0) / 10.0)

    def test_smart_equals_original_sl_report_no_division_err(self):
        # smart at the original SL (edge allowed by math but meaningless):
        # lots still anchor to original SL distance.
        p = risk.plan_pending(2449.8, 2450.0, entry=2400.0, sl=2395.0,
                              rr=3, risk_pct=1, balance=10000,
                              smart_sl=2395.0)
        self.assertAlmostEqual(p.sl, 2395.0)
        self.assertAlmostEqual(p.smart_risk_pct, 1.0, delta=1e-9)

    def test_no_smart_sl_fields_none(self):
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2440.0,
                             rr=2, risk_pct=0.5, balance=10000)
        self.assertIsNone(p.smart_sl)
        self.assertIsNone(p.smart_risk_usd)
        self.assertIsNone(p.smart_risk_pct)

    def test_smart_sl_dollar_mode_reports_dollars(self):
        # $50 risk (dollar mode), risk_pct=0; smart stop at half the
        # original distance -> $25 exposure at the smart stop.
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2440.0,
                             rr=2, risk_pct=0, balance=10000,
                             risk_usd=50.0, smart_sl=2445.0)
        self.assertAlmostEqual(p.sl, 2440.0)             # NOT relocated
        self.assertAlmostEqual(p.smart_risk_usd, 25.0)   # 50 * (5/10)
        # % of balance: 25 / 10000 * 100
        self.assertAlmostEqual(p.smart_risk_pct, 0.25)

    def test_smart_at_fill_with_auto_widen_no_division_error(self):
        # smart == fill with an auto-widened stop: dist 1.0 (not 0), so
        # smart_dist 0 divides fine and reports zero exposure.
        p = risk.plan_market(bid=2450.0, ask=2450.0, sl=2450.0,
                             rr=1, risk_pct=1, balance=10000, smart_sl=2450.0)
        self.assertAlmostEqual(p.dist, 1.0)
        self.assertAlmostEqual(p.smart_risk_usd, 0.0)
        self.assertAlmostEqual(p.smart_risk_pct, 0.0)


class DollarRisk(unittest.TestCase):
    def test_dollar_override_ignores_balance(self):
        # $50 risk on a $1M balance: same lots as $50 on $10k balance
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2440.0,
                             rr=2, risk_pct=99, balance=1000000,
                             risk_usd=50.0)
        self.assertAlmostEqual(p.risk_usd, 50.0)
        self.assertAlmostEqual(p.lots, 0.05)   # 50/(10*100), dist=10

    def test_dollar_override_pending(self):
        # real distance is placement 2400.2 - sl 2395 = 5.2
        p = risk.plan_pending(2449.8, 2450.0, entry=2400.0, sl=2395.0,
                              rr=3, risk_pct=99, balance=1,
                              risk_usd=100.0)
        self.assertAlmostEqual(p.risk_usd, 100.0)
        self.assertAlmostEqual(p.lots, 0.19)    # 100/(5.2*100)

    def test_dollar_override_zero_balance_still_works(self):
        # balance is irrelevant in dollar mode
        p = risk.plan_market(bid=2449.8, ask=2450.0, sl=2440.0,
                             rr=1, risk_pct=0, balance=0, risk_usd=25.0)
        self.assertAlmostEqual(p.risk_usd, 25.0)
        self.assertGreater(p.lots, 0.0)


if __name__ == "__main__":
    unittest.main()
