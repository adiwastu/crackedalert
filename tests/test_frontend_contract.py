"""Contract test for frontend/ui.html vs the backend command grammar.

The bot accepts a trailing --all flag on /alert and /ccalert to broadcast
to all subscribed chats, and an exact --smart-sl <price> on /m and /p (the
smart-SL price replaced the old x<mult> token). These tests ensure the
static UI still emits those tokens, so a future UI-only change can't
silently regress them.

The html is a static single-file app (no build step), so the easiest
robust check is string-level assertions on the relevant JS/markup.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_PATH = ROOT / "frontend" / "ui.html"


class FrontendContractTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.ui = UI_PATH.read_text(encoding="utf-8")

    def test_version_token_present(self) -> None:
        # The header carries a __VERSION__ token; deploy_v2.sh stamps the
        # deployed bot's version into the served copy, so the page always
        # shows the real version without manual UI edits.
        self.assertIn("__VERSION__", self.ui)

    def test_trade_card_opens_on_pending(self) -> None:
        # v2.0.103: the operator almost always places pending orders, so the
        # trade builder starts on Pending with the entry row visible.
        self.assertIn("orderType:'pending'", self.ui)
        self.assertIn('data-order-type="pending" class="active"', self.ui)
        self.assertIn('<div id="entry-fld">', self.ui)
        self.assertNotIn('<div id="entry-fld" style="display:none">', self.ui)

    def test_opencharts_prefill_bridge_present(self) -> None:
        # Chart right-clicks send a partial patch over postMessage; the page
        # fills only the fields in that patch so SL and entry survive each
        # other. Only the embedding parent may drive it.
        self.assertIn("opencharts:cracked-alert-prefill", self.ui)
        self.assertIn("applyOpenChartsPrefill", self.ui)
        self.assertIn("ev.source!==window.parent", self.ui)
        self.assertIn("fill('sl',p.stopLoss)", self.ui)
        self.assertIn("fill('inp-entry',p.entry)", self.ui)
        self.assertIn("chooseOrderType(p.orderType==='market'?'market':'pending')",
                      self.ui)
        self.assertIn("if(p.reset)", self.ui)
        self.assertIn("['sl','inp-entry','cancel-price','smart-sl']", self.ui)

    def test_alert_panel_uses_larger_type(self) -> None:
        # v2.0.105: the panel is the main working surface, so labels, inputs
        # and buttons use a larger base size.
        self.assertIn("body{font-family:Arial,sans-serif;font-size:18px", self.ui)
        self.assertIn("label{display:block;font-weight:700;font-size:15px", self.ui)
        self.assertIn("font-size:18px;border:1px solid #888", self.ui)
        self.assertIn("button{display:block;width:100%;padding:11px;font-size:18px", self.ui)

    def test_broadcast_toggles_present(self) -> None:
        # Alert-all broadcasts are exposed as checkboxes in the UI.
        self.assertIn("pa-all", self.ui)
        self.assertIn("ca-all", self.ui)
        self.assertIn("S.priceBroadcast=this.checked", self.ui)
        self.assertIn("S.candleBroadcast=this.checked", self.ui)

    def test_state_has_broadcast_flags(self) -> None:
        self.assertIn("priceBroadcast:false", self.ui)
        self.assertIn("candleBroadcast:false", self.ui)

    def test_add_price_alert_appends_all(self) -> None:
        self.assertIn("S.priceBroadcast?' --all':''", self.ui)

    def test_add_candle_alert_appends_all(self) -> None:
        self.assertIn("S.candleBroadcast?' --all':''", self.ui)

    def test_live_previews_append_all(self) -> None:
        # Unlike the old page, priceCmd/candleCmd are the single source for
        # both the preview and the copied value, so the --all flag must
        # appear in the same builder used by both.
        self.assertIn("S.priceBroadcast?' --all':''", self.ui)
        self.assertIn("S.candleBroadcast?' --all':''", self.ui)

    def test_smart_sl_field_present(self) -> None:
        # Bug was: the only smart-SL control was a opaque x-multiplier. The
        # minimal UI exposes an exact smart-SL price input instead.
        self.assertIn('id="smart-sl"', self.ui)

    def test_smart_sl_flag_emitted_on_trade(self) -> None:
        self.assertIn("base.push('--smart-sl',ss,$('smart-tf').value)",
                      self.ui)
        self.assertIn("const ss=$('smart-sl').value", self.ui)

    def test_smart_sl_timeframe_select_present(self) -> None:
        # v2.0.32: the soft candle-close stop needs a designated timeframe;
        # M5 is the default selection.
        self.assertIn('id="smart-tf"', self.ui)
        self.assertIn("<option selected>M5</option>", self.ui)

    def test_smart_sl_risk_readout_present(self) -> None:
        # The UI shows the risk at the smart stop (pending orders) or says
        # the bot reports it (market orders where the fill is unknown).
        self.assertIn("Risk at smart SL:", self.ui)
        self.assertIn("bot reports it", self.ui)

    def test_no_multiplier_control_remains(self) -> None:
        # The x-multiplier spelling was removed from the bot and the UI.
        self.assertNotIn("Lot multiplier", self.ui)
        self.assertNotIn("adj('mult'", self.ui)
        self.assertNotIn("S.mult", self.ui)
        self.assertNotIn("x-mult", self.ui)

    def test_notes_presets_datalist_present(self) -> None:
        # Notes fields are type-or-pick: a datalist offers the four presets
        # while still allowing free text.
        self.assertIn('id="note-presets"', self.ui)
        self.assertIn('<option value="ChoCh">', self.ui)
        self.assertIn('<option value="BoS">', self.ui)
        self.assertIn('<option value="LTF ChoCh">', self.ui)
        self.assertIn('<option value="LTF BoS">', self.ui)
        self.assertIn('list="note-presets"', self.ui)

    def test_builders_all_present(self) -> None:
        # All three builders must remain: trade (/m,/p), price alert, candle alert.
        self.assertIn('id="trade-cmd"', self.ui)
        self.assertIn('id="palrt-cmd"', self.ui)
        self.assertIn('id="calrt-cmd"', self.ui)

    def test_orders_panel_present(self) -> None:
        # v2.0.56: the UI lists working orders from the bot's read-only
        # GET /orders endpoint, with a per-row copy-id button for
        # /ocancel + /cancel_order.
        self.assertIn('id="orders-n"', self.ui)
        self.assertIn('id="orders-list"', self.ui)
        self.assertIn("function loadOrders", self.ui)
        self.assertIn("'/orders?token='", self.ui)
        self.assertIn("copy('+r.id+',this)", self.ui)
        self.assertIn("function renderOrders", self.ui)

    def test_token_stamp_placeholder(self) -> None:
        # v2.0.58: deploy_v2.sh stamps ALERT_STATUS_TOKEN over __TOKEN__
        # in the served copy, so the page never prompts for it. The repo
        # file must keep the placeholder so stamping is possible.
        self.assertIn("__TOKEN__", self.ui)
        self.assertIn("function ordersToken", self.ui)

    def test_ocancel_layout_present(self) -> None:
        # v2.0.59: third builder layout -- set/amend the cancel condition
        # on an existing unfilled order via /ocancel.
        self.assertIn('id="form-ocancel"', self.ui)
        self.assertIn('id="oc-btn"', self.ui)
        self.assertIn('id="oc-id"', self.ui)
        self.assertIn('id="oc-price"', self.ui)
        self.assertIn("function ocancelCmd", self.ui)
        self.assertIn("'/ocancel --id '", self.ui)
        self.assertIn("function amendCancel", self.ui)

    def test_orders_panel_shows_cancel_level(self) -> None:
        # Orders rows tag active cancel-condition watches (cancel_level
        # from GET /orders) and offer an amend shortcut into the /ocancel
        # layout.
        self.assertIn("cancel_level", self.ui)
        self.assertIn("amendCancel(", self.ui)
        self.assertIn("r.cancel_level!=null", self.ui)

    def test_card_color_accents(self) -> None:
        # v2.0.60: card 1 keeps the black buttons, card 2 (alerts +
        # conditions) is blue, card 3 (working orders) is purple.
        self.assertIn('id="card-trade"', self.ui)
        self.assertIn('id="card-alert"', self.ui)
        self.assertIn('id="card-orders"', self.ui)
        self.assertIn("#1e4bd2", self.ui)   # card 2 blue accent
        self.assertIn("#7b2ff7", self.ui)   # card 3 purple accent

    def test_candle_tf_defaults_m5(self) -> None:
        # Candle-close TF defaults to M5 (the smart-SL TF, the /ccalert
        # builder and the /later builder all preselect M5).
        self.assertEqual(self.ui.count("<option selected>M5</option>"), 3)

    def test_trade_builder_emits_named_flags(self) -> None:
        # v2.0.61: every builder copies named-flag commands (flag form is
        # the only syntax the UI produces now). v2.0.93: widen is decided
        # by the auto rule, so the builder never emits it.
        self.assertIn("'/m','--sl'", self.ui)
        self.assertIn("'/p','--entry'", self.ui)
        self.assertNotIn("'--widen'", self.ui)
        self.assertNotIn("Widen</label>", self.ui)
        self.assertIn("'--rr'", self.ui)
        self.assertIn("'--risk'", self.ui)
        self.assertIn("'--account'", self.ui)

    def test_setup_timeframe_drives_rr(self) -> None:
        # v2.0.94: RR is derived from the Setup Timeframe (M1 -> 2,
        # M5 -> 1.5); the picker only applies after a confirm, so the
        # builders read the effective RR, never a raw S.rr state.
        self.assertIn("M1 Setup", self.ui)
        self.assertIn("M5 Setup", self.ui)
        self.assertIn("function effRR", self.ui)
        self.assertIn("Override the '+effRR()+' RR set by '+S.setupTf",
                      self.ui)
        self.assertIn("S.rrOverride=null", self.ui)
        self.assertNotIn("String(S.rr)", self.ui)
        # picker expanded: 1, 1.5, 2, 2.5, 3 (the old 4 is gone)
        self.assertIn('<option>1.5</option>', self.ui)
        self.assertIn('<option>2.5</option>', self.ui)
        self.assertNotIn('<option>4</option>', self.ui)

    def test_settings_stack_one_choice_per_line(self) -> None:
        # v2.0.96: the Account/Risk/Setup/RR selects are no longer squeezed
        # into one flex row -- each choice is a full-width stacked control.
        self.assertIn('\n  <div><label>Account</label>', self.ui)
        self.assertIn('\n  <div><label>Risk %</label>', self.ui)
        self.assertIn('\n  <div><label>Setup Timeframe</label>', self.ui)
        self.assertIn('\n  <div><label>RR</label>', self.ui)
        self.assertNotIn('<div class="row">\n    <div><label>Account</label>',
                         self.ui)

    def test_all_inputs_stacked_with_clear_buttons(self) -> None:
        # v2.0.97/98: every input component is one-per-line, and EACH
        # input has its own mini clear button beside it (inside a .frow
        # row) that resets the field to its fresh default. The card-level
        # Clear buttons from 2.0.97 are gone.
        for input_id in ("inp-entry", "cancel-price", "sl", "smart-sl",
                         "smart-tf", "la-time", "la-low", "la-high",
                         "la-entry", "la-sl", "la-smart", "la-tf",
                         "la-cancel", "a-price", "a-notes", "cc-tf",
                         "cc-dir", "cc-sym", "oc-id", "oc-price"):
            self.assertIn(f'id="{input_id}"', self.ui)
        self.assertNotIn('<div class="row"><div><label>Entry</label>',
                         self.ui)
        self.assertNotIn('<div class="row"><div><label>Time (your clock)',
                         self.ui)
        # one mini clear per input field (selects are choices, no clear)
        self.assertEqual(self.ui.count('class="mini clear"'), 18)
        self.assertIn("function clearField", self.ui)
        for fid in ("sl", "inp-entry", "la-time", "cc-sym", "oc-id"):
            self.assertIn(f"onclick=\"clearField('{fid}')\"", self.ui)
        # defaults survive a clear via data-def
        self.assertIn('data-def="06:00"', self.ui)
        self.assertIn('data-def="XAUUSD"', self.ui)
        # every card accent must restate background:#fff on its clear
        # buttons -- #card-later button otherwise repaints them teal-
        # on-teal and hides the label (2.0.99 regression).
        self.assertIn("#card-later button.clear{background:#fff",
                      self.ui)
        self.assertIn("#card-alert button.clear{background:#fff",
                      self.ui)
        # the 2.0.97 card-level clears are gone
        for fn in ("clearTrade", "clearLater", "clearPriceAlert",
                   "clearCandleAlert", "clearOcancel"):
            self.assertNotIn(fn, self.ui)
        self.assertNotIn('class="clear" onclick', self.ui)

    def test_candle_tf_locked_until_smart_sl_filled(self) -> None:
        # v2.0.102: the TF select only matters with a smart SL -- the
        # label says so and the select is disabled until the field has a
        # value, in both the trade and /later cards.
        self.assertEqual(self.ui.count("Candle TF (for smart SL)"), 2)
        self.assertIn("$('smart-tf').disabled=($('smart-sl').value==='')",
                      self.ui)
        self.assertIn("$('la-tf').disabled=($('la-smart').value==='')",
                      self.ui)
        self.assertIn("select:disabled{opacity:.45;background:#eee}",
                      self.ui)

    def test_widen_banner_always_present(self) -> None:
        # v2.0.95: a persistent banner shows the widen verdict. Pending
        # orders recompute live from the typed entry/SL; market orders
        # state that the send-time fill decides.
        self.assertIn('id="widen-banner"', self.ui)
        self.assertIn("function widenBanner", self.ui)
        self.assertIn("widenBanner();", self.ui)   # called from ordReadout
        self.assertIn("WIDEN: YES", self.ui)
        self.assertIn("WIDEN: NO", self.ui)
        self.assertIn("judged at send time", self.ui)

    def test_alert_builders_emit_named_flags(self) -> None:
        self.assertIn("'/alert --price '", self.ui)
        self.assertIn("' --notes '+notes", self.ui)
        self.assertIn("'/ccalert --tf '", self.ui)
        self.assertIn("' --dir '+dir", self.ui)
        self.assertIn("' --symbol '+sym", self.ui)
        self.assertIn("'/ocancel --id '", self.ui)

    def test_no_positional_builder_output_remains(self) -> None:
        # The old positional concatenations are gone from the builders.
        self.assertNotIn("'/m',sl,widen", self.ui)
        self.assertNotIn("'/p',entry,sl", self.ui)
        self.assertNotIn("'/alert '+p", self.ui)

    def test_no_tradingview_page_reference(self) -> None:
        # The TradingView import page was deleted (too much upkeep for its
        # use); the UI must not link to /tv.html anymore.
        self.assertNotIn("tv.html", self.ui)

    def test_cancel_condition_field_present(self) -> None:
        # v2.0.57: the pending-order builder exposes the --cancel condition
        # (cancel the unfilled order if price touches the level pre-fill).
        self.assertIn('id="cancel-price"', self.ui)
        self.assertIn("Cancel if hits", self.ui)

    def test_cancel_condition_flag_emitted_on_pending(self) -> None:
        # Only the /p branch emits --cancel (market orders reject it), and
        # only when the user typed a level.
        self.assertIn("base.push('--cancel',cc)", self.ui)
        self.assertIn("const cc=$('cancel-price').value", self.ui)

    def test_cancel_condition_in_readout(self) -> None:
        self.assertIn("cancel if price hits ", self.ui)
        self.assertIn("S.orderType==='pending'&&!isNaN(cc)", self.ui)

    def test_later_builder_present(self) -> None:
        # v2.0.79: fourth builder -- a one-shot scheduled pending order
        # (/later HH:MM band_low band_high p <spec>), teal accent card.
        self.assertIn('id="card-later"', self.ui)
        self.assertIn('id="la-time"', self.ui)
        self.assertIn('id="la-low"', self.ui)
        self.assertIn('id="la-high"', self.ui)
        self.assertIn('id="la-entry"', self.ui)
        self.assertIn('id="la-sl"', self.ui)
        self.assertIn('id="later-cmd"', self.ui)
        self.assertIn("function laterCmd", self.ui)
        self.assertIn("function laterReadout", self.ui)
        self.assertIn("#0b7285", self.ui)

    def test_later_builder_emits_grammar(self) -> None:
        # v2.0.80: the rule parameters ride named flags too, so the whole
        # /later command is flag-form like every other builder. v2.0.93:
        # no widen token (the auto rule decides).
        self.assertIn("base=['/later','--time',t,'--band-low',lo,"
                      "'--band-high',hi,'p','--entry',entry,'--sl',sl",
                      self.ui)
        self.assertNotIn("'--widen',S.widen", self.ui)
        self.assertNotIn("S.widen", self.ui)
        self.assertIn("'--rr',String(effRR())", self.ui)
        self.assertIn("'--risk',String(S.risk)", self.ui)
        self.assertIn("'--account',S.acct", self.ui)
        self.assertIn("base.push('--cancel',cc)", self.ui)
        self.assertIn("base.push('--smart-sl',ss,$('la-tf').value)",
                      self.ui)

    def test_later_readout_warns_on_inverted_band(self) -> None:
        # The band is two absolute prices with low strictly below high;
        # the live preview must say so instead of emitting a command the
        # bot will refuse.
        self.assertIn("band low must be below band high", self.ui)

    def test_later_defaults_six_am(self) -> None:
        # The fire time defaults to 06:00 -- the whole point of /later.
        self.assertIn('value="06:00"', self.ui)


if __name__ == "__main__":
    unittest.main()
