"""Command parser tests, including the /help-example case the bash bot
got wrong (/alert 2450.00 approaching demand)."""

import unittest

from crackedalert.bot import handlers


class AlertParsing(unittest.TestCase):
    def test_target_only(self):
        a = handlers.parse_alert("/alert 2450.00", "XAUUSD")
        self.assertEqual((a.target, a.symbol), (2450.0, "XAUUSD"))
        self.assertEqual(a.message, "Price target reached.")


class GuardParsing(unittest.TestCase):
    def test_guard_valid(self):
        self.assertEqual(handlers.parse_guard("/guard 4467051 4080 H1"),
                         (4467051, 4080.0, "H1", False))

    def test_guard_broadcast(self):
        self.assertEqual(
            handlers.parse_guard("/guard 1 4080 m15 --all"),
            (1, 4080.0, "M15", True))

    def test_guard_invalid(self):
        for text in ["/guard", "/guard abc 4080 H1",
                     "/guard 1 abc H1", "/guard 1 4080 XX",
                     "/guard 1 4080"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_guard(text)

    KNOWN = {"XAUUSD", "EURUSD", "US30"}

    def test_with_symbol_and_message(self):
        a = handlers.parse_alert("/alert 2450.00 EURUSD watch this", "XAUUSD",
                                 self.KNOWN)
        self.assertEqual(a.symbol, "EURUSD")
        self.assertEqual(a.message, "watch this")

    def test_notes_only_not_eaten_as_symbol(self):
        # the /help example: 'approaching' must not become the symbol,
        # even though it matches the symbol regex when uppercased
        a = handlers.parse_alert("/alert 2450.00 approaching demand", "XAUUSD",
                                 self.KNOWN)
        self.assertEqual(a.symbol, "XAUUSD")
        self.assertEqual(a.message, "approaching demand")

    def test_lowercase_symbol_recognized_when_known(self):
        a = handlers.parse_alert("/alert 2450 eurusd note", "XAUUSD",
                                 self.KNOWN)
        self.assertEqual(a.symbol, "EURUSD")
        self.assertEqual(a.message, "note")

    def test_allcaps_fallback_before_first_connection(self):
        # no known set yet: only deliberate ALL-CAPS tokens count as symbols
        a = handlers.parse_alert("/alert 2450 EURUSD note", "XAUUSD", set())
        self.assertEqual(a.symbol, "EURUSD")
        b = handlers.parse_alert("/alert 2450 eurusd note", "XAUUSD", set())
        self.assertEqual(b.symbol, "XAUUSD")
        self.assertEqual(b.message, "eurusd note")

    def test_numeric_second_token_is_message(self):
        a = handlers.parse_alert("/alert 2450 2500 wait what", "XAUUSD")
        self.assertEqual(a.symbol, "XAUUSD")
        self.assertEqual(a.message, "2500 wait what")

    def test_broadcast_flag_stripped(self):
        a = handlers.parse_alert("/alert 2450 approaching demand --all",
                                 "XAUUSD", self.KNOWN)
        self.assertTrue(a.broadcast)
        self.assertEqual((a.target, a.symbol), (2450.0, "XAUUSD"))
        self.assertEqual(a.message, "approaching demand")

        b = handlers.parse_alert("/alert 2450 approach -all", "XAUUSD")
        self.assertTrue(b.broadcast)
        self.assertEqual(b.message, "approach")

    def test_no_broadcast_default(self):
        a = handlers.parse_alert("/alert 2450 plain note", "XAUUSD")
        self.assertFalse(a.broadcast)

    def test_missing_target_raises(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_alert("/alert", "XAUUSD")
        with self.assertRaises(handlers.ParseError):
            handlers.parse_alert("/alert notanumber", "XAUUSD")


class TradeParsing(unittest.TestCase):
    def test_market(self):
        t = handlers.parse_trade("/m 2440.00 2 0.5 10k", is_market=True)
        self.assertIsNone(t.entry)
        self.assertEqual(
            (t.sl, t.rr, t.risk_pct, t.account),
            (2440.0, 2.0, 0.5, "10k"))

    def test_pending(self):
        t = handlers.parse_trade("/p 2450.00 2455.00 3 1 5k",
                                 is_market=False)
        self.assertEqual(t.entry, 2450.0)
        self.assertEqual(
            (t.sl, t.rr, t.risk_pct, t.account),
            (2455.0, 3.0, 1.0, "5k"))

    def test_market_broadcast_flag(self):
        t = handlers.parse_trade("/m 2440.00 2 0.5 10k --all",
                                 is_market=True)
        self.assertTrue(t.broadcast)
        self.assertEqual(
            (t.sl, t.rr, t.risk_pct, t.account),
            (2440.0, 2.0, 0.5, "10k"))

        b = handlers.parse_trade("/m 2440.00 2 0.5 10k -all",
                                 is_market=True)
        self.assertTrue(b.broadcast)

    def test_pending_broadcast_flag(self):
        t = handlers.parse_trade("/p 2450 2455 3 1 5k --all",
                                 is_market=False)
        self.assertTrue(t.broadcast)
        self.assertEqual(t.entry, 2450.0)
        self.assertEqual(
            (t.sl, t.rr, t.risk_pct, t.account),
            (2455.0, 3.0, 1.0, "5k"))

    def test_trade_broadcast_with_smart_sl(self):
        t = handlers.parse_trade(
            "/m 2440 2 0.5 10k --smart-sl 2435 M5 --all",
            is_market=True)
        self.assertTrue(t.broadcast)
        self.assertEqual(t.smart_sl, 2435.0)
        self.assertEqual(t.smart_sl_tf, "M5")

    def test_trade_no_broadcast_default(self):
        t = handlers.parse_trade("/m 2440 2 0.5 10k", is_market=True)
        self.assertFalse(t.broadcast)

    def test_smart_sl_with_timeframe(self):
        t = handlers.parse_trade(
            "/m 2440 2 0.5 10k --smart-sl 2445.5 M5", is_market=True)
        self.assertEqual(t.smart_sl, 2445.5)
        self.assertEqual(t.smart_sl_tf, "M5")

    def test_trade_rejects_positional_cc_guard_pair(self):
        # The positional <tf> <guard_price> pair was removed: --smart-sl is
        # the only guard syntax on /m and /p.
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440 2 0.5 10k M15 4080",
                                 is_market=True)
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m 2440 2 0.5 10k --smart-sl 2435 M5 4080",
                is_market=True)

    def test_smart_sl_short_flag_and_lowercase_tf(self):
        t = handlers.parse_trade(
            "/p 2450 2455 3 1 5k -ss 2451.25 m15", is_market=False)
        self.assertEqual((t.smart_sl, t.smart_sl_tf), (2451.25, "M15"))

    def test_smart_sl_requires_timeframe(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440 2 0.5 10k --smart-sl 2445.5",
                                 is_market=True)

    def test_smart_sl_invalid_timeframe(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m 2440 2 0.5 10k --smart-sl 2445.5 W2", is_market=True)

    def test_smart_sl_rejects_cc_pair_combination(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m 2440 2 0.5 10k --smart-sl 2445.5 M5 H1 4080",
                is_market=True)

    def test_wrong_arity(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440.00 2 0.5", is_market=True)
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/p 2450 2455 3 1 5k extra",
                                 is_market=False)

    def test_old_widen_slot_gets_auto_hint(self):
        # v2.0.93: widen is decided by |entry - SL| <= 3.5, not an option.
        # The dropped positional y/n slot explains instead of failing with
        # a confusing numeric error.
        with self.assertRaises(handlers.ParseError) as cm:
            handlers.parse_trade("/m 2440.00 y 2 0.5 10k", is_market=True)
        self.assertIn("automatic", str(cm.exception))
        with self.assertRaises(handlers.ParseError) as cm:
            handlers.parse_trade("/p 2450.00 2455.00 n 3 1 5k",
                                 is_market=False)
        self.assertIn("automatic", str(cm.exception))

    def test_nonpositive_rr_or_risk(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440.00 0 0.5 10k", is_market=True)
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440.00 2 -1 10k", is_market=True)

    def test_dollar_risk_prefix(self):
        t = handlers.parse_trade("/m 2440.00 2 $50 demo", is_market=True)
        self.assertEqual(t.risk_usd, 50.0)
        self.assertEqual(t.risk_pct, 0.0)
        self.assertIsNone(t.entry)

    def test_dollar_risk_pending(self):
        t = handlers.parse_trade("/p 2400.00 2395.00 3 $100 demo",
                                 is_market=False)
        self.assertEqual(t.risk_usd, 100.0)
        self.assertEqual(t.entry, 2400.0)

    def test_dollar_risk_decimal(self):
        t = handlers.parse_trade("/m 2440.00 2 $12.50 demo",
                                 is_market=True)
        self.assertAlmostEqual(t.risk_usd, 12.5)

    def test_dollar_risk_nonpositive_rejected(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440.00 2 $0 demo", is_market=True)
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440.00 2 $-5 demo", is_market=True)

    def test_dollar_risk_bad_number(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440.00 2 $abc demo", is_market=True)

    def test_market_smart_sl(self):
        t = handlers.parse_trade("/m 2440 2 0.5 10k --smart-sl 2435 M5",
                                 is_market=True)
        self.assertAlmostEqual(t.smart_sl, 2435.0)
        self.assertEqual(t.smart_sl_tf, "M5")

    def test_pending_smart_sl(self):
        t = handlers.parse_trade("/p 2450 2440 2 0.5 10k --smart-sl 2445 H1",
                                 is_market=False)
        self.assertAlmostEqual(t.smart_sl, 2445.0)
        self.assertEqual(t.smart_sl_tf, "H1")

    def test_smart_sl_short_alias(self):
        t = handlers.parse_trade("/m 2440 2 0.5 10k -ss 2435 h1",
                                 is_market=True)
        self.assertAlmostEqual(t.smart_sl, 2435.0)
        self.assertEqual(t.smart_sl_tf, "H1")

    def test_smart_sl_restricted_timeframes(self):
        # v2.0.33: smart SL only accepts M1/M5/M15/M30/H1; higher TFs are
        # rejected even though they remain valid for alerts and CC guards.
        for tf in ("H4", "D1", "W1", "MN1"):
            with self.assertRaises(handlers.ParseError):
                handlers.parse_trade(
                    "/m 2440 2 0.5 10k --smart-sl 2435 %s" % tf,
                    is_market=True)

    def test_smart_sl_with_cc_guard_rejected(self):
        # one soft-stop guard per trade: the positional CC pair conflicts
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m 2440 2 0.5 10k --smart-sl 2435 M15 4080",
                is_market=True)

    def test_smart_sl_with_broadcast_flag_ok(self):
        t = handlers.parse_trade(
            "/m 2440 2 0.5 10k --smart-sl 2435 M15 --all",
            is_market=True)
        self.assertAlmostEqual(t.smart_sl, 2435.0)
        self.assertEqual(t.smart_sl_tf, "M15")
        self.assertTrue(t.broadcast)

    def test_smart_sl_missing_price_raises(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440 2 0.5 10k --smart-sl",
                                 is_market=True)

    def test_smart_sl_bad_number_raises(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440 2 0.5 10k --smart-sl abc",
                                 is_market=True)

    def test_old_xmult_is_rejected(self):
        # x2-style smart multiplier is no longer a valid trailing token.
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440 2 0.5 10k x2", is_market=True)

    def test_positional_cc_guard_pair_rejected(self):
        # The positional <tf> <guard_price> pair was removed from /m and
        # /p; --smart-sl (or /guard for existing positions) is the only
        # candle-close guard syntax now.
        for text in [
            "/m 2440 2 0.5 10k M15 4080",
            "/p 2450 2440 2 0.5 10k H1 2445",
            "/m 2440 2 0.5 10k M15",
            "/p 2450 2440 2 0.5 10k H1",
            "/m 2440 2 0.5 10k X99 4080",
            "/p 2450 2440 2 0.5 10k X99 2445",
            "/m 2440 2 0.5 10k M15 abc",
        ]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_trade(
                    text, is_market=text.startswith("/m"))


class NamedFlagTradeParsing(unittest.TestCase):
    """v2.0.55: full named-flag mode for /m and /p -- first token starts
    with '-', every parameter given by name, in any order."""

    def test_flag_mode_pending_full(self):
        t = handlers.parse_trade(
            "/p --entry 2450 --sl 2455 --rr 3 --risk 1 "
            "--account 5k", is_market=False)
        self.assertEqual(t.entry, 2450.0)
        self.assertEqual(
            (t.sl, t.rr, t.risk_pct, t.account),
            (2455.0, 3.0, 1.0, "5k"))

    def test_flag_mode_market_full(self):
        t = handlers.parse_trade(
            "/m --sl 2440 --rr 2 --risk 0.5 --account 10k",
            is_market=True)
        self.assertIsNone(t.entry)
        self.assertEqual(
            (t.sl, t.rr, t.risk_pct, t.account),
            (2440.0, 2.0, 0.5, "10k"))

    def test_flag_mode_aliases(self):
        t = handlers.parse_trade(
            "/p -e 2450 --stop 2455 --risk-reward 3 --risk 1 "
            "--acct 5k", is_market=False)
        self.assertEqual(t.entry, 2450.0)
        self.assertEqual(
            (t.sl, t.rr, t.risk_pct, t.account),
            (2455.0, 3.0, 1.0, "5k"))

    def test_flag_mode_rejects_widen(self):
        # --widen is gone: the auto rule decides. Reject with the hint.
        with self.assertRaises(handlers.ParseError) as cm:
            handlers.parse_trade(
                "/p --entry 2450 --sl 2455 --widen n --rr 3 --risk 1 "
                "--account 5k", is_market=False)
        self.assertIn("automatic", str(cm.exception))
        with self.assertRaises(handlers.ParseError) as cm:
            handlers.parse_trade(
                "/m --sl 2440 --widen y --rr 2 --risk 0.5 --account 10k",
                is_market=True)
        self.assertIn("automatic", str(cm.exception))

    def test_flag_mode_any_order(self):
        t = handlers.parse_trade(
            "/p --risk 1 --account 5k --rr 3 --entry 2450 --sl 2455",
            is_market=False)
        self.assertEqual(
            (t.entry, t.sl, t.rr, t.risk_pct, t.account),
            (2450.0, 2455.0, 3.0, 1.0, "5k"))

    def test_flag_mode_dollar_risk(self):
        t = handlers.parse_trade(
            "/p --entry 2450 --sl 2455 --rr 3 --risk $50 --account 5k",
            is_market=False)
        self.assertEqual(t.risk_usd, 50.0)
        self.assertEqual(t.risk_pct, 0.0)

    def test_flag_mode_missing_required(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/p --entry 2450 --rr 3 --risk 1 --account 5k",
                is_market=False)
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m --sl 2440 --rr 2 --risk 0.5", is_market=True)

    def test_flag_mode_missing_pending_entry(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/p --sl 2455 --rr 3 --risk 1 --account 5k",
                is_market=False)

    def test_flag_mode_entry_rejected_on_market(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m --entry 2450 --sl 2455 --rr 3 --risk 1 --account 5k",
                is_market=True)

    def test_flag_mode_unknown_option(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m --sl 2440 --rr 2 --risk 0.5 --account 10k "
                "--frobnicate x", is_market=True)

    def test_flag_mode_smart_sl(self):
        t = handlers.parse_trade(
            "/p --entry 2450 --sl 2455 --rr 3 --risk 1 --account 5k "
            "--smart-sl 2448 M15", is_market=False)
        self.assertEqual((t.smart_sl, t.smart_sl_tf), (2448.0, "M15"))

    def test_flag_mode_broadcast_anywhere(self):
        t = handlers.parse_trade(
            "/p --all --entry 2450 --sl 2455 --rr 3 --risk 1 --account 5k",
            is_market=False)
        self.assertTrue(t.broadcast)
        self.assertEqual(t.entry, 2450.0)


class CancelConditionParsing(unittest.TestCase):
    """v2.0.55: --cancel <price> on /p and the /ocancel command."""

    def test_pending_cancel_condition(self):
        t = handlers.parse_trade(
            "/p 2450 2455 3 1 5k --cancel 2490", is_market=False)
        self.assertEqual(t.cancel_price, 2490.0)
        self.assertIsNone(t.smart_sl)

    def test_pending_cancel_with_smart_sl_and_all(self):
        t = handlers.parse_trade(
            "/p 2450 2455 3 1 5k --cancel 2490 --smart-sl 2448 M5 --all",
            is_market=False)
        self.assertEqual(t.cancel_price, 2490.0)
        self.assertEqual((t.smart_sl, t.smart_sl_tf), (2448.0, "M5"))
        self.assertTrue(t.broadcast)

    def test_pending_cancel_any_order_in_rest(self):
        t = handlers.parse_trade(
            "/p 2450 2455 3 1 5k --smart-sl 2448 M5 --cancel 2490",
            is_market=False)
        self.assertEqual(t.cancel_price, 2490.0)
        self.assertEqual((t.smart_sl, t.smart_sl_tf), (2448.0, "M5"))

    def test_flag_mode_cancel_condition(self):
        t = handlers.parse_trade(
            "/p --entry 2450 --sl 2455 --rr 3 --risk 1 --account 5k "
            "--cancel 2490", is_market=False)
        self.assertEqual(t.cancel_price, 2490.0)
        self.assertEqual(t.entry, 2450.0)

    def test_no_cancel_condition_by_default(self):
        t = handlers.parse_trade("/p 2450 2455 3 1 5k", is_market=False)
        self.assertIsNone(t.cancel_price)

    def test_market_cancel_condition_rejected(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/m 2440 2 0.5 10k --cancel 2000",
                                 is_market=True)
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/m --sl 2440 --rr 2 --risk 0.5 --account 10k "
                "--cancel 2000", is_market=True)

    def test_cancel_missing_price(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/p 2450 2455 3 1 5k --cancel",
                                 is_market=False)

    def test_cancel_bad_number(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade("/p 2450 2455 3 1 5k --cancel abc",
                                 is_market=False)

    def test_cancel_trailing_garbage_rejected(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_trade(
                "/p 2450 2455 3 1 5k --cancel 2490 extra",
                is_market=False)

    def test_ocancel_valid(self):
        self.assertEqual(handlers.parse_ocancel("/ocancel 4467051 4612"),
                         (4467051, 4612.0))

    def test_ocancel_invalid(self):
        for text in ["/ocancel", "/ocancel 4467051",
                     "/ocancel abc 4612", "/ocancel 4467051 abc",
                     "/ocancel 4467051 4612 extra"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_ocancel(text)


class CandleAlertParsing(unittest.TestCase):
    def test_full(self):
        a = handlers.parse_cc_alert(
            "/ccalert M15 2450 above XAUUSD breakout", "XAUUSD")
        self.assertEqual(a.timeframe, "M15")
        self.assertEqual(a.target, 2450.0)
        self.assertEqual(a.direction, "ABOVE")
        self.assertEqual(a.symbol, "XAUUSD")
        self.assertEqual(a.message, "breakout")

    def test_default_symbol_and_message(self):
        a = handlers.parse_cc_alert("/ccalert H1 2400 below", "XAUUSD")
        self.assertEqual(a.symbol, "XAUUSD")
        self.assertEqual(a.direction, "BELOW")
        self.assertIn("target", a.message)

    def test_lowercase_direction(self):
        a = handlers.parse_cc_alert("/ccalert M5 1.10 above", "EURUSD")
        self.assertEqual(a.direction, "ABOVE")

    def test_bad_timeframe(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_cc_alert("/ccalert X99 2450 above", "XAUUSD")

    def test_bad_direction(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_cc_alert("/ccalert M15 2450 sideways", "XAUUSD")

    def test_missing_args(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_cc_alert("/ccalert M15 2450", "XAUUSD")
        with self.assertRaises(handlers.ParseError):
            handlers.parse_cc_alert("/ccalert", "XAUUSD")

    def test_bad_price(self):
        with self.assertRaises(handlers.ParseError):
            handlers.parse_cc_alert("/ccalert M15 abc above", "XAUUSD")

    def test_broadcast_flag(self):
        a = handlers.parse_cc_alert(
            "/ccalert M15 2450 above XAUUSD breakout --all", "XAUUSD")
        self.assertTrue(a.broadcast)
        self.assertEqual(a.symbol, "XAUUSD")
        self.assertEqual(a.message, "breakout")

        b = handlers.parse_cc_alert("/ccalert M15 2450 above --all", "XAUUSD")
        self.assertTrue(b.broadcast)
        self.assertEqual(b.symbol, "XAUUSD")

    def test_no_broadcast_default(self):
        a = handlers.parse_cc_alert("/ccalert M15 2450 above", "XAUUSD")
        self.assertFalse(a.broadcast)


class NamedFlagCommandParsing(unittest.TestCase):
    """v2.0.61: named-flag form for every command's parameters.

    /alert, /ccalert, /guard and /ocancel flag mode triggers when the
    first argument starts with '-'. Flag mode is strict: every parameter
    is named (--notes/--message carries multiword text), --all is peeled
    off anywhere (including off the end of a --notes value).
    """

    def test_alert_flag_mode_full(self):
        a = handlers.parse_alert(
            "/alert --price 2450 --symbol EURUSD --notes watch this --all",
            "XAUUSD", {"EURUSD", "XAUUSD"})
        self.assertEqual(a.target, 2450.0)
        self.assertEqual(a.symbol, "EURUSD")
        self.assertEqual(a.message, "watch this")
        self.assertTrue(a.broadcast)

    def test_alert_flag_mode_defaults(self):
        a = handlers.parse_alert("/alert --price 2450", "XAUUSD")
        self.assertEqual((a.target, a.symbol), (2450.0, "XAUUSD"))
        self.assertEqual(a.message, "Price target reached.")
        self.assertFalse(a.broadcast)

    def test_alert_flag_mode_target_alias_and_message_alias(self):
        a = handlers.parse_alert(
            "/alert --target 2450 --message approaching demand", "XAUUSD")
        self.assertEqual(a.target, 2450.0)
        self.assertEqual(a.message, "approaching demand")

    def test_alert_flag_mode_errors(self):
        for text in ["/alert --symbol XAUUSD",
                     "/alert --price abc",
                     "/alert --price 2450 --frobnicate x",
                     "/alert --price 2450 2450"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_alert(text, "XAUUSD")

    def test_alert_flag_all_peeled_from_notes(self):
        a = handlers.parse_alert(
            "/alert --price 2450 --notes hello there --all", "XAUUSD")
        self.assertEqual(a.message, "hello there")
        self.assertTrue(a.broadcast)

    def test_ccalert_flag_mode_full(self):
        c = handlers.parse_cc_alert(
            "/ccalert --tf M15 --price 2450 --dir above --symbol EURUSD "
            "--notes breakout --all", "XAUUSD")
        self.assertEqual(c.timeframe, "M15")
        self.assertEqual(c.target, 2450.0)
        self.assertEqual(c.direction, "ABOVE")
        self.assertEqual(c.symbol, "EURUSD")
        self.assertEqual(c.message, "breakout")
        self.assertTrue(c.broadcast)

    def test_ccalert_flag_mode_defaults(self):
        c = handlers.parse_cc_alert(
            "/ccalert --tf H1 --price 2400 --dir below", "XAUUSD")
        self.assertEqual(c.symbol, "XAUUSD")
        self.assertIn("target reached", c.message)
        self.assertFalse(c.broadcast)

    def test_ccalert_flag_mode_direction_alias(self):
        c = handlers.parse_cc_alert(
            "/ccalert --timeframe M5 --price 1.10 --direction above",
            "EURUSD")
        self.assertEqual((c.timeframe, c.direction), ("M5", "ABOVE"))

    def test_ccalert_flag_mode_errors(self):
        for text in ["/ccalert --price 2450",
                     "/ccalert --tf X9 --price 2450 --dir above",
                     "/ccalert --tf M15 --price abc --dir above",
                     "/ccalert --tf M15 --price 2450 --dir sideways",
                     "/ccalert --tf M15 --price 2450 --dir above junk"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_cc_alert(text, "XAUUSD")

    def test_guard_flag_mode_full(self):
        self.assertEqual(
            handlers.parse_guard(
                "/guard --id 4467051 --price 4080 --tf H1 --all"),
            (4467051, 4080.0, "H1", True))

    def test_guard_flag_mode_aliases(self):
        self.assertEqual(
            handlers.parse_guard(
                "/guard --position-id 7 --timeframe m15 --price 4080"),
            (7, 4080.0, "M15", False))

    def test_guard_flag_mode_errors(self):
        for text in ["/guard --price 4080 --tf H1",
                     "/guard --id abc --price 4080 --tf H1",
                     "/guard --id 1 --price x --tf H1",
                     "/guard --id 1 --price 4080 --tf X99",
                     "/guard --id 1 --price 4080 --tf H1 stray"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_guard(text)

    def test_ocancel_flag_mode_full(self):
        self.assertEqual(
            handlers.parse_ocancel(
                "/ocancel --id 4467051 --price 4612"),
            (4467051, 4612.0))

    def test_ocancel_flag_mode_aliases(self):
        self.assertEqual(
            handlers.parse_ocancel("/ocancel --order 1 --cancel 4612"),
            (1, 4612.0))

    def test_ocancel_flag_mode_errors(self):
        for text in ["/ocancel --price 4612",
                     "/ocancel --id abc --price 4612",
                     "/ocancel --id 1 --price x",
                     "/ocancel --id 1 --price 4612 stray"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_ocancel(text)

    def test_account_flag_mode(self):
        self.assertEqual(
            handlers.parse_account("/orders --account demo"), "demo")
        self.assertEqual(
            handlers.parse_account("/orders --acct live100k"), "live100k")
        self.assertEqual(handlers.parse_account("/positions demo"), "demo")

    def test_account_flag_mode_errors(self):
        for text in ["/orders", "/orders --frobnicate x"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_account(text)

    def test_id_account_flag_mode(self):
        self.assertEqual(
            handlers.parse_id_account(
                "/close --id 4467051 --account live100k"),
            (4467051, "live100k"))
        self.assertEqual(
            handlers.parse_id_account(
                "/cancel_order --position 42 --acct demo"),
            (42, "demo"))
        self.assertEqual(
            handlers.parse_id_account("/close 4467051 live100k"),
            (4467051, "live100k"))

    def test_id_account_flag_mode_errors(self):
        for text in ["/close", "/close --account demo",
                     "/close --id abc --account demo",
                     "/close 4467051"]:
            with self.assertRaises(handlers.ParseError):
                handlers.parse_id_account(text)


if __name__ == "__main__":
    unittest.main()
