# Builds the Strategy Tester variant from the indicator so both stay in sync.
# Round 11: the 2nd plan trades as its own entry id "LSP2" (pyramiding 2, close rule ANY, per-id position reads).
# Round 12: each exit names how it filled in the trade list (comment_profit / comment_loss): the target name at its limit,
# 'SL' at the stop, 'BE' once the stop sits at the entry (before, a stop fill showed the exit id, e.g. 'TP1' with a loss).
# Round 13: the plan's own stop management carries over unchanged: after TP1 the breakeven stop sits at the entry + the
# 'Breakeven lock (R)', cut back to the close of the bar that moves it (usually a small win rather than a 0.00 trade the tester
# counts as no win; a TP1 bar that closes at the entry leaves it at the entry, and one that closes back through the entry ends
# the plan at that close: 'plan ended'), and with 'After TP2, stop to TP1'
# (Breakeven on) the stop of what is left steps to TP1 on the first close past TP1 after TP2; such a fill reads 'TP1 lock'.
# Round 14: each plan is sized so that its stop loses 'Risk per plan (% of balance)' (default 1 %) of the starting capital plus
# closed profit, in whole contracts (at least one), measured over the larger of the plan's risk and the distance from the close it
# fills at to its stop; at 0 the fixed 'Contracts per trade' is used as before. The scale-out shares
# split that size within one contract of equal parts, and the header charges 0.5 per contract on every order (1 point a round
# trip at $1 a point, the cost the Edge report deducts by default).
# The checklist panel, the Edge report table and the alert() messages are left out of the strategy build: they are display only
# (no order reads them, and the indicator shows them), and without them the build stays under TradingView's compiled-size limit
# (CE10117: the round-11 strategy build with them counted 103,006 tokens against 100,256).
import re, sys
SRC = sys.argv[1] if len(sys.argv) > 1 else "/home/user/claude-code/liquidity-sweep-planner/Liquidity_Sweep_Planner.pine"
DST = sys.argv[2] if len(sys.argv) > 2 else "/home/user/claude-code/liquidity-sweep-planner/Liquidity_Sweep_Planner_Strategy.pine"
src = open(SRC, encoding="utf-8").read()
old = 'indicator("Liquidity Sweep Planner", shorttitle = "LSP", overlay = true, max_boxes_count = 500, max_lines_count = 500, max_labels_count = 500, max_bars_back = 500, dynamic_requests = true)'
assert old in src
# margin_long / margin_short = 0: Pine v6 defaults both to 100 %, and a plan's contracts cannot be funded from the initial capital
# at 100 % margin (three NQ futures, or the 33 index-CFD contracts that 1 % risk puts on a 30-point stop), so every entry would
# be refused and the tester would stay empty. The tester therefore never checks leverage.
# commission 0.5 per contract on every order (the entry and each exit): a round trip costs 1 point per contract at $1 a point,
# the default 'Spread + costs per trade (points)' the Edge report deducts; the Properties tab can change it.
# pyramiding = 2: the plan ("LSP") and the 2nd plan ("LSP2", always the plan's side) may both be open; close_entries_rule = "ANY":
# each strategy.exit / strategy.close acts on its own entry id (under the default FIFO an exit would close the oldest trade first,
# so the 2nd plan's exits could close the plan's contracts). With one id open at a time, as with the 2nd plan off, both settings
# trade exactly as before.
new = 'strategy("Liquidity Sweep Planner · Backtest", shorttitle = "LSP-BT", overlay = true, max_boxes_count = 500, max_lines_count = 500, max_labels_count = 500, max_bars_back = 500, dynamic_requests = true, initial_capital = 100000, commission_type = strategy.commission.cash_per_contract, commission_value = 0.5, margin_long = 0, margin_short = 0, pyramiding = 2, close_entries_rule = "ANY", process_orders_on_close = true, calc_on_every_tick = false)'
out = src.replace(old, new, 1)
out = out.replace("//  Liquidity Sweep Planner\n", "//  Liquidity Sweep Planner — STRATEGY BUILD for the Strategy Tester (same engine as the indicator)\n", 1)
assert "STRATEGY BUILD" in out
out = re.sub(r"^alertcondition\(.*\n", "", out, flags=re.M)
CUT = "// ───────────────────────────── Checklist text (last bar only)"
assert out.count(CUT) == 1
out = out[:out.index(CUT)] + "// (The checklist panel, the Edge report table and the alerts are left out of the strategy build: the indicator shows them.)\n"

# ⑩ Backtest inputs right after markDays (the last indicator input when the backtest inputs were first added): TradingView
# matches saved inputs by their order, so inputs the indicator adds later come after these and never move them
md = [l for l in out.split("\n") if l.startswith("markDays    = input.int(")]
assert len(md) == 1, md
BT_INPUTS = """// ⑩ Backtest inputs (strategy build only), right after the inputs the first backtest build had, so the indicator's later inputs
// come after them and a saved tester chart keeps 'Contracts per trade' in place
const string GBT = "⑩ Backtest"
btQty       = input.float(3, "Contracts per trade", minval = 0.01, step = 1, group = GBT, tooltip = "Fixed size of every plan while 'Risk per plan' is 0 (it replaces the Properties tab's order size)")
btExit      = input.string("Scale out at each target", "Exits", options = ["Scale out at each target", "All at TP1", "All at the last target"], group = GBT, tooltip = "Scale out: thirds / halves in whole contracts · All at TP1: win rate ≈ TP1 hit rate (a timed-out plan closes at market)")"""
out = out.replace(md[0] + "\n", md[0] + "\n" + BT_INPUTS + "\n", 1)
# 'Risk per plan' (round 14) right after stepTp2, the last input when it was added: it keeps its place (input 197) when the
# indicator adds inputs later, as those come after it
st2 = [l for l in out.split("\n") if l.startswith("stepTp2     = input.bool(")]
assert len(st2) == 1, st2
RISK_INPUT = """// ⑩ Backtest sizing (strategy build only), after every older input so a saved tester chart keeps its settings
btRiskPct   = input.float(1, "Risk per plan (% of balance)", minval = 0, maxval = 10, step = 0.25, group = GBT, tooltip = "A full stop loses this % of capital + closed profit · whole contracts, min 1 · 0 = Contracts per trade")"""
out = out.replace(st2[0] + "\n", st2[0] + "\n" + RISK_INPUT + "\n", 1)
out += '''
// ───────────────────────────── Backtest orders (strategy build only) ─────────────────────────────
// Enters at the close of the bar on which a plan becomes ACTIVE (the indicator books its entry at that same
// close), scales out at the targets with the plan's own stop (the plan's Breakeven setting moves it to the entry + the
// lock after TP1, and 'After TP2, stop to TP1' moves it to TP1 on a close past TP1 after TP2), and flattens when the plan ends or another plan takes its place (a runner handed
// over to a setup that is live at once re-enters on the next bar's close). 'All at TP1' exits everything at TP1,
// so the tester's win rate comes close to the TP1 hit rate the indicator's panel shows (the tester also counts a plan closed
// at its time-out, and fills on the raw high / low); 'All at the last target' is one exit at the farthest one.
// The 2nd plan (same side as the plan) trades the same way as its own entry id "LSP2", with its own stop, targets and
// size, and is flattened when it ends; "LSP" reads only its own open size, so an open "LSP2" never changes
// the plan's orders. An entry waits a bar while the other id still holds a position on the other side (the bar one plan's
// close order is still unfilled), so the tester never holds a long and a short at once. With the 2nd plan off no "LSP2"
// order is ever sent and the "LSP" orders are exactly those of a one-id build.
// Size: with 'Risk per plan (% of balance)' above 0 (default 1), each plan and each 2nd plan gets the whole number of contracts,
// at least one, whose loss at its stop is that share of the balance: the starting capital plus closed profit, so it compounds and
// a running plan's open profit does not count. The loss is measured over the larger of the plan's risk R and the distance from the
// close the tester fills at to the stop, × the point value: on a plan entered at its own activation close the two are the same,
// and a late re-entry or a limit-mode fill that closes past its limit never risks more than the setting. The size is fixed at the
// entry; a 2nd plan risks the same again. At 0 every plan gets 'Contracts per trade'.
// (The ⑩ Backtest inputs are declared after the markDays input, and 'Risk per plan' after stepTp2: see there.)
btSplit = btExit == "Scale out at each target"
// signed size of the open trades of one entry id (the tester's position_size adds both plans together)
f_idPos(string id) =>
    s = 0.0
    i = 0
    while i < strategy.opentrades
        s += strategy.opentrades.entry_id(i) == id ? strategy.opentrades.size(i) : 0.0
        i += 1
    s
btPos1 = f_idPos("LSP")
btPos2 = f_idPos("LSP2")
// money per point and contract in the account currency (the symbol's point value, converted when the Properties tab sets another
// account currency)
btPtVal = nz(strategy.convert_to_account(syminfo.pointvalue), syminfo.pointvalue)
// the size of a new plan with risk R (points)
f_btSize(float R) =>
    btRiskPct > 0 and R > 0 ? math.max(1, math.floor((strategy.initial_capital + strategy.netprofit) * btRiskPct / 100 / (R * btPtVal))) : btQty
var float btQ1 = na
var int btPlanBar = na
// a plan that has just become ACTIVE while its own id is flat (and no 2nd-plan trade is open on the other side): enter at this close
btNew = confirmed and st.plState == 2 and btPos1 == 0 and btPos2 * st.plDir >= 0 and (na(btPlanBar) or btPlanBar != st.plBar)
btPlanBar := btNew ? st.plBar : btPlanBar
if btNew
    // the trade list carries what R needs: grade · model · sweep (ext / int) · the plan's risk in points (entry → original stop,
    // so a late entry after the stop moved to breakeven still shows it) · TP1 in R
    btRisk = st.plR
    btQ1 := f_btSize(math.max(btRisk, math.abs(close - st.plSl)))
    strategy.entry("LSP", st.plDir == 1 ? strategy.long : strategy.short, qty = btQ1, comment = st.plGrade + " " + st.plModel + (nz(st.plCat) >= 10 ? " ext " : " int ") + str.tostring(btRisk, "#.##") + "pt TP1 " + str.tostring(math.abs(array.get(st.plTps, 0) - st.plEntry) / btRisk, "#.##") + "R")
// the exits are sent on the entry bar and again on every bar in the position, so they follow the plan's stop; none while the tester is flat
if confirmed and st.plState == 2 and btPlanBar == st.plBar and (btNew or btPos1 != 0)
    slNow = st.plSl
    nT = array.size(st.plTps)
    // a partial exit is a whole number of contracts worked out here, so the split does not depend on how the tester rounds a share,
    // and it is only sent while the position still holds its share (on the entry bar, then until it has filled): TP1 takes a third
    // of the plan's size (half with two targets) rounded down and TP2 what brings the two to two thirds rounded down, so every
    // share is within one contract of an equal split; the last exit carries no size and takes what is left, so no contract is ever
    // without a stop and a target
    btP1 = math.floor(btQ1 / (nT == 3 ? 3 : 2))
    btP2 = math.floor(2 * btQ1 / 3) - btP1
    // the trade list names how each exit filled: the target at its limit, 'SL' at the stop, 'BE' once the stop sits at the entry
    // (+ the lock), 'TP1 lock' once it sits at TP1
    slTxt = f_slTag(st.plBe, slNow, st.plTps)
    if btSplit and nT >= 2 and btP1 > 0 and (btNew or btPos1 * st.plDir > btQ1 - btP1)
        strategy.exit("TP1", "LSP", qty = btP1, limit = array.get(st.plTps, 0), stop = slNow, comment_profit = "TP1", comment_loss = slTxt)
    if btSplit and nT == 3 and btP1 > 0 and (btNew or btPos1 * st.plDir > btQ1 - btP1 - btP2)
        strategy.exit("TP2", "LSP", qty = btP2, limit = array.get(st.plTps, 1), stop = slNow, comment_profit = "TP2", comment_loss = slTxt)
    strategy.exit("TP last", "LSP", limit = array.get(st.plTps, btExit == "All at TP1" ? 0 : nT - 1), stop = slNow, comment_profit = btExit == "All at TP1" ? "TP1" : "TP last", comment_loss = slTxt)
if confirmed and btPos1 != 0 and (st.plState != 2 or btPlanBar != st.plBar)
    strategy.close("LSP", comment = "plan ended")
// the 2nd plan: the same rules on its own id, exit ids and bar (a 2nd plan handed over gets a new bar, so the old trade is flattened)
var float btQ2 = na
var int bt2Bar = na
bt2New = confirmed and p2.state == 2 and btPos2 == 0 and btPos1 * p2.dir >= 0 and (na(bt2Bar) or bt2Bar != p2.bar)
bt2Bar := bt2New ? p2.bar : bt2Bar
if bt2New
    btQ2 := f_btSize(math.max(p2.R, math.abs(close - p2.sl)))
    strategy.entry("LSP2", p2.dir == 1 ? strategy.long : strategy.short, qty = btQ2, comment = "2nd " + p2.grade + " " + p2.model + (nz(p2.cat) >= 10 ? " ext " : " int ") + str.tostring(p2.R, "#.##") + "pt TP1 " + str.tostring(math.abs(array.get(p2.tps, 0) - p2.entry) / p2.R, "#.##") + "R")
if confirmed and p2.state == 2 and bt2Bar == p2.bar and (bt2New or btPos2 != 0)
    n2 = array.size(p2.tps)
    b2P1 = math.floor(btQ2 / (n2 == 3 ? 3 : 2))
    b2P2 = math.floor(2 * btQ2 / 3) - b2P1
    s2Txt = "2nd " + f_slTag(p2.be, p2.sl, p2.tps)
    if btSplit and n2 >= 2 and b2P1 > 0 and (bt2New or btPos2 * p2.dir > btQ2 - b2P1)
        strategy.exit("2nd TP1", "LSP2", qty = b2P1, limit = array.get(p2.tps, 0), stop = p2.sl, comment_profit = "2nd TP1", comment_loss = s2Txt)
    if btSplit and n2 == 3 and b2P1 > 0 and (bt2New or btPos2 * p2.dir > btQ2 - b2P1 - b2P2)
        strategy.exit("2nd TP2", "LSP2", qty = b2P2, limit = array.get(p2.tps, 1), stop = p2.sl, comment_profit = "2nd TP2", comment_loss = s2Txt)
    strategy.exit("2nd TP last", "LSP2", limit = array.get(p2.tps, btExit == "All at TP1" ? 0 : n2 - 1), stop = p2.sl, comment_profit = btExit == "All at TP1" ? "2nd TP1" : "2nd TP last", comment_loss = s2Txt)
if confirmed and btPos2 != 0 and (p2.state != 2 or bt2Bar != p2.bar)
    strategy.close("LSP2", comment = "2nd plan ended")
'''
open(DST, "w", encoding="utf-8").write(out)
print("strategy build written")
