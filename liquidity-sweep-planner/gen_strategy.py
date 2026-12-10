# Builds the Strategy Tester variant from the indicator so both stay in sync.
import re, sys
SRC = sys.argv[1] if len(sys.argv) > 1 else "/home/user/claude-code/liquidity-sweep-planner/Liquidity_Sweep_Planner.pine"
DST = sys.argv[2] if len(sys.argv) > 2 else "/home/user/claude-code/liquidity-sweep-planner/Liquidity_Sweep_Planner_Strategy.pine"
src = open(SRC, encoding="utf-8").read()
old = 'indicator("Liquidity Sweep Planner", shorttitle = "LSP", overlay = true, max_boxes_count = 500, max_lines_count = 500, max_labels_count = 500, max_bars_back = 500, dynamic_requests = true)'
assert old in src
# margin_long / margin_short = 0: Pine v6 defaults both to 100 %, and three index-futures contracts cannot be funded from the
# initial capital at 100 % margin, so every entry would be refused and the tester would stay empty
new = 'strategy("Liquidity Sweep Planner · Backtest", shorttitle = "LSP-BT", overlay = true, max_boxes_count = 500, max_lines_count = 500, max_labels_count = 500, max_bars_back = 500, dynamic_requests = true, initial_capital = 100000, margin_long = 0, margin_short = 0, process_orders_on_close = true, calc_on_every_tick = false)'
out = src.replace(old, new, 1)
out = out.replace("//  Liquidity Sweep Planner\n", "//  Liquidity Sweep Planner — STRATEGY BUILD for the Strategy Tester (same engine as the indicator)\n", 1)
assert "STRATEGY BUILD" in out
out = re.sub(r"^alertcondition\(.*\n", "", out, flags=re.M)

# ⑩ Backtest inputs right after markDays (the last indicator input when the backtest inputs were first added): TradingView
# matches saved inputs by their order, so inputs the indicator adds later come after these and never move them
md = [l for l in out.split("\n") if l.startswith("markDays    = input.int(")]
assert len(md) == 1, md
BT_INPUTS = """// ⑩ Backtest inputs (strategy build only), right after the inputs the first backtest build had, so the indicator's later inputs
// come after them and a saved tester chart keeps 'Contracts per trade' in place
const string GBT = "⑩ Backtest"
btQty       = input.float(3, "Contracts per trade", minval = 0.01, step = 1, group = GBT, tooltip = "Order size of every backtest trade. It replaces the order size of the Properties tab.")
btExit      = input.string("Scale out at each target", "Exits", options = ["Scale out at each target", "All at TP1", "All at the last target"], group = GBT, tooltip = "Scale out: thirds / halves in whole contracts · All at TP1: win rate ≈ TP1 hit rate (a timed-out plan closes at market)")"""
out = out.replace(md[0] + "\n", md[0] + "\n" + BT_INPUTS + "\n", 1)
out += '''
// ───────────────────────────── Backtest orders (strategy build only) ─────────────────────────────
// Enters at the close of the bar on which a plan becomes ACTIVE (the indicator books its entry at that same
// close), scales out at the targets with the plan's own stop (the Breakeven setting of the plan moves it to
// the entry after TP1), and flattens when the plan ends or another plan takes its place (a runner handed
// over to a setup that is live at once re-enters on the next bar's close). 'All at TP1' exits everything at TP1,
// so the tester's win rate comes close to the TP1 hit rate the panel shows (the tester also counts a plan closed
// at its time-out, and fills on the raw high / low); 'All at the last target' is one exit at the farthest one.
// (The ⑩ Backtest inputs are declared after the markDays input, see there.)
btSplit = btExit == "Scale out at each target"
var int btPlanBar = na
// a plan that has just become ACTIVE while the tester is flat: enter at this close
btNew = confirmed and st.plState == 2 and strategy.position_size == 0 and (na(btPlanBar) or btPlanBar != st.plBar)
btPlanBar := btNew ? st.plBar : btPlanBar
if btNew
    // the trade list carries what R needs: grade · model · sweep (ext / int) · the plan's risk in points (entry → original stop,
    // so a late entry after the stop moved to breakeven still shows it) · TP1 in R
    btRisk = st.plR
    strategy.entry("LSP", st.plDir == 1 ? strategy.long : strategy.short, qty = btQty, comment = st.plGrade + " " + st.plModel + (nz(st.plCat) >= 10 ? " ext " : " int ") + str.tostring(btRisk, "#.##") + "pt TP1 " + str.tostring(math.abs(array.get(st.plTps, 0) - st.plEntry) / btRisk, "#.##") + "R")
// the exits are sent on the entry bar and again on every bar in the position, so they follow the plan's stop; none while the tester is flat
if confirmed and st.plState == 2 and btPlanBar == st.plBar and (btNew or strategy.position_size != 0)
    slNow = st.plSl
    nT = array.size(st.plTps)
    // a partial exit is a whole number of contracts worked out here, so the split does not depend on how the tester rounds a share,
    // and it is only sent while the position still holds its share (on the entry bar, then until it has filled);
    // the last exit carries no size and takes what is left, so no contract is ever without a stop and a target
    btPart = math.floor(btQty / (nT == 3 ? 3 : 2))
    if btSplit and nT >= 2 and btPart > 0 and (btNew or strategy.position_size * st.plDir > btQty - btPart)
        strategy.exit("TP1", "LSP", qty = btPart, limit = array.get(st.plTps, 0), stop = slNow)
    if btSplit and nT == 3 and btPart > 0 and (btNew or strategy.position_size * st.plDir > btQty - 2 * btPart)
        strategy.exit("TP2", "LSP", qty = btPart, limit = array.get(st.plTps, 1), stop = slNow)
    strategy.exit("TP last", "LSP", limit = array.get(st.plTps, btExit == "All at TP1" ? 0 : nT - 1), stop = slNow)
if confirmed and strategy.position_size != 0 and (st.plState != 2 or btPlanBar != st.plBar)
    strategy.close("LSP", comment = "plan ended")
'''
open(DST, "w", encoding="utf-8").write(out)
print("strategy build written")
