# Round 7 audit notes (working file)
Eight on-paper audits of `G2S_Compass.pine` at commit ffddb57, run for the request "higher win rate and more signals". **Status: implemented.** The findings were checked against the code, merged and built into the round-7 indicator (see the README section *Round 7*). That build was then traced through hand-made bar sequences in several verification passes, and every confirmed finding was fixed before delivery. The text below is the original audit, kept for reference: several claims were refined or dropped during verification, so where it disagrees with the README or the code, those win. Nothing was compiled or backtested in this environment.

---

## Lens: funnel (8 findings, not verified)

### funnel-1 · Pending plans are cancelled at every new leg extreme ('Expired · target first'): re-arm churn, duplicate alerts, and no plan on the bar the retest starts
- kind: defect · confidence: high · proxy delta: 77 · scope delta: 1 · verifier: unchecked

**Claim.** Since the last round a retest plan is armed on the gap's confirming candle, where its TP1 is the leg extreme printed so far or a level price has already traded through (targets are tested against the entry only, never against price). The next bar that reaches TP1 expires the plan, the same bar may not re-save it, and the bar after re-arms it with a new alert. The per-session cap used to stop this loop after two rounds; it now hands the slot back, so nothing stops it.

**Evidence.** L1805-1807 f_lifeStep (pending): `else if n > 0 and (d == 1 ? high >= array.get(L.tps, 0) : low <= array.get(L.tps, 0))` -> `endState := 5`, `result := "Expired · target first"`. f_candidates L2135 / L2139 / L2144 / L2149 compares every level with `entry` only (`L > entry`, `s.hi > entry`, `p.price > entry`, `st.legExt > entry`); f_tpOk L2160 admits anything >= minTp1R (0.5) R from the entry. saveSlot L2325 ends with `(nz(st.plEndBar, -1) != bar_index or (st.plState == 4 and st.plDir != dirNow))`: no save on the expiry bar. L1943-1944 free the gap (`st.plFvg.used := false`), L1916-1917 return the cap slot (new last round; round6.diff shows the old code returned it for state 6 only), so the next bar re-arms: L2544 `st.nPlans += 1`, L2557 `newPlan := true` (another NEW IDEA alert). On the expiry bar a shadow is started for the same gap (L2510-2513) and dropped one bar later without decrementing sh.nPlans (L2516-2517), which inflates 'Filtered'.
Worked example (NQ 1m, ATR 10, London low 21,500): 09:47 L 21,492 H 21,507 C 21,503 (sweep). 09:48 O 21,503 C 21,515 (displacement, CISD). 09:49 L 21,512 H 21,526 C 21,524: FVG 21,507-21,512, CE 21,509.50, stop 21,489.50, R 20. Pool at >= entry + 10: leg extreme 21,526 (0.83 R), pivot high 21,541 (1.58 R): pending saved, alert 1. 09:50 H 21,531 >= 21,526: expired. 09:51 re-armed, alert 2 (TP1 21,536). 09:52 H 21,539: expired. 09:53 alert 3. 09:54 H 21,541.5: expired. 09:55 L 21,508 (through the CE) C 21,511 (inside the gap): `beyond >= 0` (L2049) is false, nothing is armed. 09:56 C 21,519 arms an untouched plan that never fills. The trader's limit from alert 1 filled at 21,509.50 and reached 21,526; the panel shows three expired ideas and no trade. When a VP level lies between entry + 0.5 R and price at arming, TP1 is behind price and the plan flips every second bar until the gap is 40 bars old.

**Proposed change.** Five small edits. (1) f_lifeStep L1805-1806: `array.get(L.tps, 0)` -> `array.get(L.tps, n - 1)` (both sides) and `endState := 5` -> `endState := 6`; result text unchanged. A pending plan is obsolete only when its FINAL target (>= 1 R by minLastR) printed before the fill, which is what the published engines behind this rule cancel on; state 6 already means 'never a trade' in f_planEnd (not counted, slot returned, drawing cleared, gap freed). (2) Candidate block, before L2458 `pri = array.new<float>()`: add `tRef = d == 1 ? math.max(entry, close - tick) : math.min(entry, close + tick)`; in L2462 and L2464 replace `entry` by `tRef` (`pocL > tRef : pocL < tRef`, `farL > tRef : farL < tRef`); L2466 `f_candidates(d, entry)` -> `f_candidates(d, tRef)`. Targets must be ahead of price; distances are still measured from the entry (f_pickTargets keeps `entry`). (3) saveSlot L2325: `(nz(st.plEndBar, -1) != bar_index or (st.plState == 4 and st.plDir != dirNow))` -> `(nz(st.plEndBar, -1) != bar_index or st.plState == 6 or (st.plState == 4 and st.plDir != dirNow))`, so the zone is re-armed with fresh targets on the same bar. (4) Save branch: insert before L2518 `if st.plState == 1`: `retgt = st.plState == 6 and st.plEndBar == bar_index and st.plDir == d and st.plEntry == entry`; L2557 `newPlan := true` -> `newPlan := not retgt` (no second alert for the same order). (5) Lifecycle chain, insert before L2014 `else if k == 1 and es != 0`: `else if k == 1 and es == 6` / `sh.state := 0` / `sh.nPlans -= 1` / `sh.lastFvgBar := -1` / `sh.lastBrkBar := -1` / `sh.lastOteBar := -1` (the shadow follows the same lifecycle and may be re-followed with fresh targets). Add '6 = final target printed before the fill' to the comment above f_lifeStep.

**Effect on signals.** Filled ideas up by roughly 8-15 % on paper: the retest that starts on or right after a new-extreme bar is no longer missed (about one armed gap in ten; about half of the cases where a level sits behind price). Duplicate NEW IDEA alerts for one setup fall from 3-6 to 1 and 'Saved · N' stops counting re-arms, so the saved count itself goes down while fills go up.

**Effect on win rate.** Small and honest. TP1 stays the first liquidity ahead of price at arming instead of being re-based to the final leg extreme (0.8 R instead of 1.6 R in the example). Targets behind price can no longer be credited: today a VP Retest (entry = the level, L2422) whose POC lies between the level and the confirming close is ticked as TP1 on the next bar (L2462), a win nobody could take; those disappear. The win test itself is untouched.

**Risk.** A plan that is re-targeted keeps the entry and stop of its alert but not its TP list (panel and plan tab are current). A pending whose final target printed and that cannot be re-armed vanishes without an expired tag (it was never filled; win % unaffected). State 6 now persists until the next save: checked against every reader of plState (L2021, L2272, L2325, L2768, L2797-2798; gen_strategy.py keys on plState == 2 only). No new built-ins; every construct already exists in the file.

### funnel-2 · Sweep window of 3 bars is 3 minutes on a 1m chart and 15 minutes on a 5m chart: the same raid is a sweep on one chart and a break on the other
- kind: signals · confidence: high · proxy delta: 26 · scope delta: 0 · verifier: unchecked

**Claim.** A raid is a clock event. With sweepBars = 3 a level that stays closed through for three 1m closes is marked taken as a break; a taken level is never tested again, so the reclaim two minutes later produces no sweep, no idea and no plan, while the 5m chart of the same tape registers the sweep.

**Evidence.** f_sesUpdate L818 / L831: `if hiSw or bar_index - s.hiBreachBar + 1 >= sweepBars` -> `s.hiTaken := true`, `s.hiClosed := not hiSw`; L813 / L826 only test levels with `not s.hiTaken` / `not s.loTaken`; f_pivScan L892 applies the same window to pivots. sweepBars is a raw input (L78), not mapped by the preset.
Worked example (NQ, 08:30 news, London low 21,480). 1m: 08:31 L 21,474 C 21,477; 08:32 L 21,469 C 21,472; 08:33 L 21,466 C 21,471 -> third bar: loTaken = true, loClosed = true (a break). 08:36 closes 21,487, 08:37-08:39 displace to 21,512 and leave a 1m FVG 21,489-21,495: the panel reads 'No qualifying sweep' and London Low is gone from 'Liq left' until tomorrow's London session completes. 5m: the 08:30 candle closes 21,473 (bar 1), the 08:35 candle closes above 21,480 (bar 2 of 3): sweep, extreme 21,466, idea, CISD, plan.

**Proposed change.** After L247 (`chartSec = timeframe.in_seconds(timeframe.period)`) add `sweepWin = chartSec < 300 ? math.round(sweepBars * 300 / chartSec) : sweepBars` (15 bars on 1m, 5 on 3m, unchanged from 5m up). L818 and L831: `>= sweepBars` -> `>= sweepWin`. L892: `>= sweepBars` -> `>= (p.eq and p.eqN >= 2 ? sweepWin : sweepBars)`, so EQH / EQL clusters get the clock window and plain internal pivots keep three bars (otherwise internal sweep events roughly double on 1m). Tooltip L78 (106 characters): "Swept = trades through, closes back within N bars (5m bars on faster charts); still through after = break." Ship together with funnel-6: more multi-bar sweeps make same-bar double sweeps more likely.

**Effect on signals.** 1m: about +30-50 % recognised external sweeps (paper estimate: roughly one reclaim raid in three at a session level stays through for 4-15 one-minute closes) and proportionally more saved ideas, since every later condition is unchanged. 5m: none.

**Effect on win rate.** None expected: these are exactly the raids the 5m chart already trades, and the stop is the farthest print of the whole raid as before.

**Risk.** A level stays 'untaken' for up to 15 minutes while price is through it (Liq left, level line). The sweep registers at the reclaim, so the raid extreme can be 2-3 ATR away and the stop ladder refuses some at 4 ATR. Long raids are weaker rejections than one-candle wicks (true on 5m today). Compile: int * int / int is a float in v6 and math.round returns int (same pattern as L2354).

### funnel-3 · A close back through the swept level ends the idea for good, because the level is already taken, and it kills the second-sweep re-entry on its own reaction candle
- kind: signals · confidence: high · proxy delta: 35 · scope delta: 1 · verifier: unchecked

**Claim.** The rule added in the win-rate round assumed that 'the next close back above it is a new sweep event'. It is not: the first sweep set the level taken, so nothing can re-qualify. Worse, after a deeper print re-bases the sweep, the first reaction bar that closes on the far side of the level sets reactOK and is killed in the same pass; that is the normal shape of the second-sweep re-entry the last round set out to enable.

**Evidence.** L1476-1477: `else if st.reactOK and not na(st.swLevel) and (st.swDir == 1 ? close < st.swLevel : close > st.swLevel)` -> `st.swDir := 0`. It runs after Step 4, which sets `st.reactOK := true` on the same bar (L1419-1425). The re-base (L1390-1408) keeps st.swLevel and st.swExternal. L818-819 / L831-832 set hiTaken / loTaken at the first sweep and L813 / L826 skip taken levels, so no second sweep event exists. README, Starvation round item 6: 'The bar that takes the stop now re-bases the sweep ... that re-based sweep is neither cooled nor spent.'
Worked example (NQ 1m, ATR 10, London low 21,500): 09:36 L 21,493 C 21,502 (sweep). 09:37 C 21,514 (displacement). FVG 21,504-21,511, CE 21,507.50, stop 21,490.50, filled 09:40. 09:44 L 21,489: stop, re-base. 09:45 L 21,481 C 21,484. 09:46 hammer O 21,486 L 21,478 H 21,492 C 21,488: Sharp Reversal sets reactOK; close 21,488 < 21,500 -> swDir := 0. 09:47 C 21,503; 09:48 L 21,500 H 21,512 leaves FVG 21,492-21,500; rally to 21,540. No context, no plan. First-sweep variant: the sweep bar is a hammer (reaction at once), the next 1m bar closes 0.50 below the level, the idea is dead and the displacement three bars later has no sweep to belong to.

**Proposed change.** (1) After L1260 declare `var int beyondN = 0`. (2) Insert before L1467 (`if st.swDir != 0`), same indentation: `beyondN := (st.swDir == 1 or st.swDir == -1) and not na(st.swLevel) and (st.swDir == 1 ? close < st.swLevel : close > st.swLevel) ? beyondN + 1 : 0`. (3) Replace L1476-1477 by four lines: `else if beyondN >= sweepWin` / `st.swDir := 0` / `else if beyondN > 0` / `st.reactType := ""` and `st.reactOK := false`. Meaning: one close beyond the level voids the reaction (a fresh displacement or reversal must close back inside the level before any plan can be armed); a full sweep window of consecutive closes beyond it is a break and ends the idea whether or not a reaction ever printed. `sweepWin` is the variable of funnel-2; without funnel-2 write `math.max(sweepBars, math.round(900 / chartSec))`.

**Effect on signals.** About +15-25 % of sweep ideas reach a plan on 1m (a close back through the level after the reclaim is the common 1m case; deep second sweeps hit the rule almost always), +5-10 % on 5m. A failed sweep also releases the working direction after one window instead of being re-armed for 30 bars at every new extreme, so with-trend VP ideas are evaluated sooner.

**Effect on win rate.** None claimed. The protection is kept in another form: no plan can be armed while the reaction is void, and the stop is still the raid's extreme.

**Risk.** Ideas can re-qualify around a level price keeps crossing (choppy tape); bounded by the break rule and the cooldown after a stop-out. On 5m an idea with no reaction that sits three closes beyond its level now ends (before it survived, but only until its reaction bar closed beyond the level). The 'Directional reaction' alert can fire for a reaction voided on the same bar (cosmetic; guard Step 4 with a close-inside test if wanted, about +20 proxy). Statement-level if chains with branches of different types already exist (L1099-1102).

### funnel-4 · The ideas-per-session cap counts every filled idea: after two winners nothing more is saved until the next session opens
- kind: both · confidence: medium · proxy delta: 12 · scope delta: 0 · verifier: unchecked

**Claim.** Under Balanced the cap is two filled ideas per session bucket (a third only as A+), winners included. The trader's own row (Filtered 108 at 63 % against Saved 6 at 67 %) says the setups the non-grade gates refuse win as often as the ones they keep, so a pure count cap removes signals without buying win rate. Counting stop-outs keeps the brake where it protects (a session the model is out of phase with) and lifts it where it does not.

**Evidence.** L260 `sesIdeaCap = isStrict ? 1 : isBal ? 2 : isOrig ? 0 : sesIdeaCapIn`. L2475-2480: `capKey = tradeWindow == "Any" ? nz(sesOpenTime, fvgSes) : kzSeq`, `capOK = sesIdeaCap == 0 or cntNow < sesIdeaCap or (apExtra and gradeNow == "A+" and cntNow < sesIdeaCap + 1)`. sesOpenTime is set only when a shown session opens (L1273-1274: Asia 20:00, London 02:00, NY AM 09:30, NY PM 13:30), so the NY AM bucket runs 09:30-13:30. f_planEnd L1916-1917 returns the slot only for a replaced plan or an 'Expired' pending; an idea that reached TP1 keeps it.
Worked example (1m, NY AM): idea 1 saved 09:48, TP1 at 10:05. Idea 2 saved 10:22, TP1 at 10:40. 11:05 London high swept, displacement, FVG, grade A, target present: cntNow = 2, capOK false, Decision 'NO · ideas-per-session cap', the setup runs as a shadow. Nothing can be saved for the next 2 h 25 min.

**Proposed change.** f_planEnd L1916: `if state == 6 or (state == 5 and str.startswith(result, "Expired"))` -> `if state == 6 or (state == 5 and (isBal or str.startswith(result, "Expired"))) or (isBal and st.plHit >= 1)`. Under Balanced every ending except a stop-out before TP1 (state 4 with plHit == 0) returns the slot: the cap becomes two stop-outs per session, a further idea after that only as A+. Strict and Custom keep the checklist rule. Preset tooltip L168: '2/VP session' -> '2 stops/session' (it is already 113 characters; trim elsewhere), and the README preset paragraph.

**Effect on signals.** NY sessions on 1m: from at most 2-3 filled ideas per bucket to typically 3-5 when the first ones reach TP1; no change after two stop-outs. Overnight buckets rarely reach the cap.

**Effect on win rate.** Neutral if outcomes inside a session are independent; slightly positive if stop-outs cluster, because the extra ideas all come after a TP1 and never after a second stop. Nothing is relabelled.

**Risk.** More ideas means more stop-outs in absolute numbers on a day that alternates win and loss. It departs further from the checklist's 'one setup per session' (Strict still applies it). No compile risk: one boolean expression; isBal is declared at L251, above f_planEnd.

### funnel-5 · The high and low of the session in progress are never external liquidity
- kind: signals · confidence: medium · proxy delta: 72 · scope delta: 2 · verifier: unchecked

**Claim.** Only the last completed instance of each session and PDH / PDL are sweepable levels. The low of the morning so far, swept at 10:20, is an 'Internal Low' like any 5-bar pivot, so under Balanced the idea needs a VP cross in its direction to pass the quality floor. It is the most traded intraday pool in the method ('Did price take out a recent high or low?').

**Evidence.** L750 comment: 'Developing instance: drawn lighter, never sweepable until it completes'; f_sesUpdate L794-806 only move dHi / dLo, the sweep test L812-838 runs on `s.hi` / `s.lo` of the committed instance; tooltip L68: 'Closed session: full colour, sweepable; forming: lighter, not yet'. L1356: `st.swExternal := (hiSweep ? sweepHiExt : sweepLoExt) or (hiSweep ? intHiEq : intLoEq) or extendExt` (ledger level or EQ cluster only). L2472 floorOK needs `st.swDir == d and st.swExternal` or `st.vpDir == d`.
Worked example (NQ 1m, ATR 10): NY AM low so far 21,450 printed 09:52, a confirmed pivot from 09:57. 10:18 L 21,444 C 21,453: sweep name 'Internal Low', swExternal false. 10:19-10:21 displacement to 21,476 (leg 32 points = 3.2 ATR), CISD done, FVG 21,456-21,462. No VP level was crossed upward in the last 60 bars: floorOK false, 'NO · quality floor · no external sweep'. A sweep of yesterday's lunch low would have qualified.

**Proposed change.** (1) type Piv, after L531: add `bool ses`. (2) f_pivAdd L847: add `ses = false` to Piv.new(...) and insert after it: `for s in sessions` / `if s.active and price == (isHigh ? s.dHi : s.dLo)` / `nw.ses := true` (the pivot is the running extreme of one of the six tracked sessions, shown or not). (3) f_pivScan L869-870: `hiEq = ""`, `loEq = ""`; L885: `hiEq := p.ses ? "Session High" : p.eq and p.eqN >= 2 ? "EQH" : ""`; L890: `loEq := p.ses ? "Session Low" : p.eq and p.eqN >= 2 ? "EQL" : ""` (the tuple now returns names). (4) After L1297 add `intHiNm = "Internal High"` and `intLoNm = "Internal Low"`; L1308-1309 become `intHiEq := eqH != ""`, `intLoEq := eqL != ""`, `intHiNm := intHiEq ? eqH : intHiNm`, `intLoNm := intLoEq ? eqL : intLoNm`. (5) L1338: `newName = hiSweep ? (sweepHiExt ? sweepHiName : intHiNm) : (sweepLoExt ? sweepLoName : intLoNm)`. The external flag (L1356) and the sweep mark (L1381-1382) already key on intHiEq / intLoEq. Optional: L859 keep 40 pivots instead of 24 so an extreme that is 3-4 hours old on 1m is still stored; with funnel-2 give these pivots the long window: `(p.ses or (p.eq and p.eqN >= 2) ? sweepWin : sweepBars)`.

**Effect on signals.** The largest single source of new candidates: on paper it roughly doubles the external sweep events (4-8 a day from the ledger; the running high / low of an active session is raided and reclaimed several times), on 1m and 5m alike.

**Effect on win rate.** Unknown. A session extreme holds more stops than yesterday's lunch low, which already counts; but on a trend day every fade of a new session high becomes an external idea (the trend-day lock is 'Score only' under Balanced).

**Risk.** Counter-trend ideas on trend days: bounded by the break rule of funnel-3, the two-stop cap of funnel-4 and the grade; if the first chart shows them losing, require `st.trendDir != -newDir` for a ses-grade sweep. A flagged pivot stays flagged after its session completes, where it duplicates the ledger level (harmless: the ledger name wins on the same bar). Compile: two tuple elements change from bool to string at the single call site L1301; Piv.new is called once.

### funnel-6 · Internal-pivot noise overturns a live external idea: two-sided internal candles, a quiet period counted in bars (75 minutes on 5m), and an opposite pivot wick before the reaction
- kind: signals · confidence: high · proxy delta: 26 · scope delta: 0 · verifier: unchecked

**Claim.** The README says an internal sweep against an external, reaction-confirmed idea does not overturn it. A candle that wicks a plain pivot on both sides does: it sets Review, erases the idea (the external level is taken and cannot come back) and starts a quiet period measured in bars. Before the reaction prints, a single opposite pivot wick replaces the external sweep as well.

**Evidence.** L1320: `twoSided = hiSweep and loSweep and (sweepHiExt == sweepLoExt)` is true when both sides are internal; L1324-1335 then set `st.swDir := 2`, `st.reactOK := false`, `twoSidedBar := bar_index` with no sameIdea / keepExt test (those exist only on the one-sided path, L1346-1348). L2320: `bar_index - twoSidedBar <= reviewQuiet` with reviewQuiet = 15 (L276): 15 minutes on 1m, 75 minutes on 5m. L2329 skips every candidate while `st.swDir == 2`. L1347: `keepExt = st.swDir == -newDir and st.swExternal and st.reactOK and not (hiSweep ? sweepHiExt : sweepLoExt)` needs the reaction.
Worked example (NQ 1m): London-low idea with reaction and CISD done; the leg is 1.3 ATR, so nothing is armed yet. Price pauses between a pivot high 21,520 and a pivot low 21,512. 10:02 H 21,521.5 L 21,510.5 C 21,516 sweeps both: Review, quiet until 10:17, idea gone. 10:05 the pullback tags the displacement FVG at 21,507.5 and leaves; the Decision row reads 'WAIT · two-sided sweep, let it resolve'. On 5m the same candle blocks saving until 11:15.

**Proposed change.** (1) L1320-1323 become: `hiX = sweepHiExt or intHiEq` / `loX = sweepLoExt or intLoEq` / `twoSided = hiSweep and loSweep and hiX and loX` / `if hiSweep and loSweep and not twoSided` / `hiSweep := hiX` / `loSweep := loX`. Review only when both sides are session levels or EQ clusters; a mixed candle takes its external side as today; two plain pivots are ignored and the live idea stands. (2) L2320: `bar_index - twoSidedBar <= reviewQuiet` -> `(bar_index - twoSidedBar) * chartSec <= reviewQuiet * 60`; input label L200 'and (bars) after a two-sided sweep' -> 'and (min) after a two-sided sweep'. (3) L1347: `st.reactOK` -> `(st.reactOK or nz(st.rebaseBar, -1) != st.swBar)`: an external sweep not yet re-based by a deeper print is also protected while it waits for its reaction (at most reactWindow bars).

**Effect on signals.** 1m: a few wiped ideas and 15-minute blocks a day removed (paper estimate +5-10 % ideas). 5m: the block shrinks from 75 to 15 minutes. Needed with funnel-2.

**Effect on win rate.** None: a quiet period after two noise pivots protects nothing; the Review for a candle that takes two real levels is kept.

**Risk.** A candle that sweeps an EQ cluster on one side and a plain pivot on the other now takes the EQ side instead of Review. An internal sweep that really starts the opposite move is ignored for up to 30 bars after a fresh external sweep (it becomes the idea once the external one is re-based or expires). No compile risk.

### funnel-7 · No CISD level when the sweep candle closes in the idea's direction and the candle before it is not opposite: the shift then waits for the 10-bar swing
- kind: signals · confidence: medium · proxy delta: 15 · scope delta: 0 · verifier: unchecked

**Claim.** f_cisd looks for the run of opposite-coloured candles ending at the sweep candle. If the sweep candle is a hammer that closes up and the candle before it is a small up candle or a doji, the run is empty, cisdLvl stays na and only a close beyond the 10-bar high can confirm the shift, usually after the first retest of the displacement gap.

**Evidence.** L899-908: `k = (d == 1 ? close < open : close > open) ? 0 : 1`; the while loop needs `close[k] < open[k]` at its first step, otherwise `lvl` is never assigned and `[lvl, hi, lo, k - 1]` returns na. L1433: `cisdOK = not na(st.cisdLvl) and ...`; under 'Either' (L1434) the shift then rests on `oldOK`, a close beyond st.swOpp, the 10-bar high / low before the sweep (L1255-1256, L1364).
Worked example (NQ 1m, low sweep of 21,500): 09:45 O 21,512 C 21,503. 09:46 O 21,503 C 21,504.5 (small up candle). 09:47 O 21,504.5 L 21,492 H 21,506 C 21,505 (sweep, closes up). Run empty, cisdLvl na; the 10-bar high is 21,531. 09:48 C 21,517, FVG 21,506-21,511; retest 09:51 at 21,508.5 and away; the close above 21,531 comes at 09:58. The Decision row reads 'WAIT · no structure shift (CISD / MSS) yet' through the whole entry. Had 09:47 closed one tick below its open, the level would have been its open (21,504.5) and the shift done at 09:48.

**Proposed change.** f_cisd L908: `[lvl, hi, lo, k - 1]` -> `[na(lvl) ? (d == 1 ? high : low) : lvl, hi, lo, k - 1]`. With an empty run the level is the sweep candle's own high (low sweep) or low (high sweep): a body close beyond the reversal candle. It is never easier than the existing one-candle case (that candle's open). cisdRunHi / cisdRunLo stay na, so the breaker falls to the swing-candle branch (L1448-1457), as it already does for long runs.

**Effect on signals.** About 10-16 % of sweeps have this shape on paper (the sweep candle closes with the idea about 45 % of the time; the candle before it is not opposite in about 35 % of those); roughly half of them now shift before the first retest: +5-8 % candidates.

**Effect on win rate.** None expected.

**Risk.** The dotted CISD line is drawn at the sweep candle's extreme in these cases; the shift arrives earlier, so slightly more early plans. No compile risk (a tuple element may be an expression).

### funnel-8 · Cooldown: a stopped price-action idea also cools the VP cross that happened to be alive, so the re-based sweep is cooled after all
- kind: signals · confidence: medium · proxy delta: 7 · scope delta: 0 · verifier: unchecked

**Claim.** The last round exempts the re-based sweep from the cooldown through coolSwBar, but the stop-out still stores the current VP cross. While that cross stays the VP context in the same direction, `cooled` is true for the re-based sweep too, and the second-sweep re-entry is refused as 'cooldown after a stop-out'.

**Evidence.** f_planEnd L1924-1926: `st.coolDir := st.plDir`, `st.coolSwBar := nz(st.rebaseBar, -1) == bar_index ? -1 : st.swBar`, `st.coolVpBar := st.vpBar` (for every stopped plan, whatever its context). L2322: `cooled = coolStop and dirNow == nz(st.coolDir) and ((st.swDir == dirNow and st.swBar == nz(st.coolSwBar, -1)) or (st.vpDir == dirNow and st.vpBar == nz(st.coolVpBar, -1)))`. A VP-led plan resets the VP context when it ends (L1938-1939), so the second clause only ever bites after a price-action stop-out.
Worked example (NQ 1m, ATR 10): PD VAL 21,470 crossed upward at 09:20 (vpDir 1, valid 60 bars). London low 21,500 swept 09:36, long filled, stopped 09:44 at 21,490.5. Price never closed below 21,470 - ATR and crossed no VP level downward, so the context is alive and coolVpBar = the 09:20 bar. 09:46-09:49 second sweep, displacement, new FVG: `st.vpDir == dirNow and st.vpBar == st.coolVpBar` -> cooled; Decision 'NO · cooldown after a stop-out' until the cross expires at 10:20.

**Proposed change.** f_planEnd L1926: `st.coolVpBar := st.vpBar` -> `st.coolVpBar := st.swDir == st.plDir ? -1 : st.vpBar` (the VP clause is stored only when the stopped idea had no sweep of its own direction, i.e. its context was the VP cross).

**Effect on signals.** Small: about 10-15 % of stop-outs leave a same-direction VP cross alive; those re-entries become possible (+1-3 % ideas).

**Effect on win rate.** none

**Risk.** After a price-action stop-out a VP Hold / VP Retest from the same cross is no longer cooled (a different model with its own stop). No compile risk.

**Auditor notes.** FILES. Read-only on the repository; nothing in /home/user/claude-code/g2s-compass/ was changed. Scratch: /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/funnel/patch.py applies each finding to a copy of base.pine with unique-anchor asserts; /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/funnel/all.pine is the combined result. Every proxyDelta / scopeDelta above was measured with proxy.py and scopes.sh on those copies, each finding alone. All eight together: +274 proxy, +4 scopes (47,793 / 525); scan.py reports no new undefined name. No finding adds a request.*() call, an input or a function. Nothing was compiled (no Pine runtime); every percentage is a paper estimate. Dependencies: funnel-3 uses sweepWin from funnel-2; funnel-2 should ship with funnel-6.

FUNNEL, Balanced with default inputs (line; value; unit; share of textbook setups lost at that step, on paper).
1 Levels L684-691, L779-839: last completed Asia / London / NY AM / NY PM / Full NY / Lunch high and low, PDH / PDL; 5-bar pivots, 24 kept (L843-860); EQ clusters within max(2 ticks, 0.1 ATR), 150 bars. Extremes of the session in progress excluded (funnel-5).
2 Sweep L813-838, L877-893: through and close back within sweepBars 3 bars; wrong unit for a raid; about 30-40 % of 1m raids (funnel-2).
3 Priority L1320-1385: two-sided -> Review plus reviewQuiet 15 bars; protection needs the reaction (funnel-6).
4 Re-base L1388-1409: a deeper print voids displacement, shift and zones; a price rule, fine.
5 Reaction L1412-1425 within reactWindow 30 bars (L1472): body >= 1.0 ATR and half the range, or a 0.25-ATR FVG, or range >= 1.2 ATR with wick >= 1.5 body. 30 min against 150 min, but not binding since any small FVG counts (under 5 %).
6 Shift L1431-1439, 'Either': CISD (run of at most 12 candles) or a close past the 10-bar swing; bars are the right unit for structure; 10-16 % have no CISD level (funnel-7).
7 Level loss L1476: about 20-30 % of 1m ideas, most deep second sweeps (funnel-3).
8 Idea life: thesisWindow 120 bars after the reaction (L1474): 2 h on 1m (enough), 10 h on 5m (long, not a choke).
9 Leg >= 1.5 chart ATR from the wick (L2342-2343): 12-18 points on 1m, 30-45 on 5m; it delays rather than refuses, but on 1m it is often still short at the first retest (about 20 %). Left alone: it is the only strength test left after the last round.
10 Zone L2040-2069, L2347-2365: IFVG Retest, IFVG Close, FVG nearest the wick, mapped 3m / 5m (1m only), Breaker, OTE; formed after the sweep and within zoneMaxAge 40 bars; >= 0.3 ATR (stored >= 0.25 ATR, mapped >= 10 points); close on the trade side. 40 min against 200 min.
11 Stop L2100-2126, L2429-2431: wick if within 4 ATR, else a pivot or the far edge at >= 0.5 ATR; buffer max(4 ticks, 0.25 ATR, 4 % of the leg); refused under 0.5 ATR or over 4 ATR (about 10 %: long legs with the gap in the upper half).
12 Targets L2128-2194: up to 3, each >= 0.5 R from the entry, 0.25 R apart, within 8 ATR, last >= 1 R, one liquidity level (the leg extreme counts); about 10 % 'no target', mostly overnight. Levels behind price are admitted (funnel-1).
13 Grade L2214-2241: A = 3 points beyond the gate points; the largest filter (roughly 60-70 % outside the killzones, 40 % inside). Scoring lens.
14 Gates L2472-2485: floor (external sweep, or a VP cross in direction within vpWindow 60 bars), value location (neutral after an external sweep plus shift), cap (funnel-4), 15:30-15:45 reversals, replace rule.
15 Slot L2320-2325: 5 minutes after a session opens (clock), 15 bars after a two-sided candle, 15:45-16:00, cooldown (funnel-8), one plan at a time, not the bar a plan ended.
16 Pending L1790-1821: 20 bars, then re-armed on the next bar while the zone is under 40 bars (so 20 is churn, not loss); TP1 first (funnel-1); zone closed through; fill = touch of the 50 % plus one close beyond the zone.

HYPOTHESIS (a), bar windows starve the 1m chart: mixed. Wrong unit, 1m starved: sweepBars (3 min against 15); vpWindow 60 and smtValid 120 (the VP-aligned and SMT points and the floor's VP clause live 1 h / 2 h on 1m, 5 h / 10 h on 5m: scoring lens); zoneMaxAge for mapped 3m / 5m gaps (a 5m gap is 10 bars old when detected on 1m and has 30 minutes left, against 195 on the 5m chart; a fix in L2354 / L2356 measures about +10 proxy, not proposed because the published engines cited in the win-rate round cancel within about six bars of the gap's own timeframe). Right unit, structure measured in bars: mssLook, cisdMaxRun, pivLen, eqMaxAge, holdBars. Clock events but not binding on 1m: reactWindow, thesisWindow. Deliberately short on 1m (win-rate round): pendingBars, zoneMaxAge for chart gaps. Reversed, 5m starved: reviewQuiet (75 minutes), and planMaxBars 90 / pendingBars 20 hold the single slot for 7.5 h / 100 min on 5m (slot lens). The cap is in clock sessions, so it binds about five times harder against the 1m opportunity set.

HYPOTHESIS (b), an expired pending leaves its gap 'used': refuted. L1943-1944: `if (state == 5 or state == 6) and not na(st.plFvg) and result != "Expired · stop swept before entry" and result != "Expired · full fill before entry"` -> `st.plFvg.used := false`. The gap is re-armed on the next bar; that re-arm is the churn of funnel-1. What is lost is only a retest after the zone is 40 bars old.

HYPOTHESIS (c), most of the 108 were refused by the cap or the slot: not supported as stated. 'Filtered · N' is sh.nPlans (L2849), the number of shadows started (L1889). It includes sibling zones of an idea that already has a plan ('weaker than the pending plan', 'a plan is already active') and shadows started on an expiry bar and dropped a bar later without a decrement (L2516-2517). Under the old key (round6.diff: `capKey = tradeWindow == "Any" ? fvgSes : kzSeq`, slot returned for state 6 only) six saved ideas mean the cap was full in at most three VP sessions; a 1m chart holds ten or more, so in most sessions another gate refused, most likely the quality floor (internal-pivot sweeps are the commonest sweep and need a VP cross) and the value-location bias. What the row does support: every Filtered idea passed the grade and was refused by a non-grade gate, and they won 63 % against 67 % on six ideas (an interval of roughly plus or minus 35 points). The non-grade gates as a set show no measurable edge; which one costs what needs sh.why tallied by class (evidence lens).

LEFT ALONE ON PURPOSE (decided in earlier rounds): near-edge entry and the shallowest gap first (win-rate round D1, D12, F7), pending 40 bars (D10), the 5m-ATR arming distance and the 1-ATR stop floor (removed last round), the re-sweep guard, legMinAtr, minTradeGapAtr 0.3, maxSlAtr 4, maxTpAtr 8, minTp1R 0.5, minLastR 1.0, tpSepR, needLiqTp, openQuietMin, and the value-location bias (overnight its reference is the 2.5-hour PM profile, L1087-1089).

NEIGHBOURS, one line each. Slot: the replace rule (L2484) and the pick order move the saved plan to the deepest zone, and the displacement FVG then runs as a shadow. Decision / lifecycle: a limit at the 50 % is filled at the touch, but the plan needs a close beyond the zone and reports 'zone failed before entry' as expired when that close never comes; VP Retest goes ACTIVE at the level price after the bar has closed away from it. Realizability: overnight (1m ATR 3-6) the minimum stop is 0.5 ATR = 1.5-3 points, inside the IG spread; a floor on R in points would cut signals that cannot be traded.

---

## Lens: lifecycle (10 findings, verified)

### lifecycle-1 · 'Target first' expiry plus instant re-arm: one setup is saved, expired and re-alerted every second bar
- kind: defect · confidence: high · proxy delta: 47 · scope delta: -1 · verifier: confirmed

**Claim.** A pending plan's provisional TP1 can sit at or below the current price (targets are filtered against the entry, not the price) or be the running leg's own extreme. It then prints on the next bar, the plan ends as 'Expired · target first', the expiry frees the zone and the session slot, and the same zone is saved again one bar later with a new NEW IDEA alert. Since last round returned the slot of unfilled pendings, nothing caps this loop.

**Evidence.** • f_candidates filters against the entry, not the price: 2135 `if not na(L) and (d == 1 ? L > entry : L < entry)` (same test at 2139-2155); f_tpOk 2160 only asks `math.abs(p - entry) >= minTp1R * R`. The entry is the gap's 50 %, price is above it.
• f_lifeStep 1805-1807, tested before the touch / confirm branch at 1814: `else if n > 0 and (d == 1 ? high >= array.get(L.tps, 0) : low <= array.get(L.tps, 0))` -> `endState := 5`, `result := "Expired · target first"`.
• f_planEnd 1916-1917 returns the slot for every 'Expired…' result and 1943-1944 sets `st.plFvg.used := false`; saveSlot (2325) only blocks the expiry bar itself (`nz(st.plEndBar, -1) != bar_index`).
• On the expiry bar the same candidate starts a shadow (2510-2512, reason 'same bar as the last result'); when the plan re-saves, 2516-2517 sets `sh.state := 0` but never takes it out of `sh.nPlans`, so 'Filtered · N' grows too.
• Trace, 1m, ATR 10: sweep wick 0, gap 13 / 20 confirmed on bar N (close 32, leg high 34) -> entry 16.5, stop -2.5, R 19, admissible targets from 26. (a) A VP level at 27 is TP1: bar N+1 has high >= 32 >= 27 -> expired; N+2 saved again; N+3 expired … for as long as price stays above 27 (up to 'Zone retest within' 40 bars). (b) No such level, TP1 = leg high 34: every bar with a new high expires the plan, the next bar re-saves it with the new high.
• Replay of exactly these rules on a driftless walk (mc2.py): 12.7 NEW IDEA alerts and 12.2 '○' tags per setup in case (a), 4.8 and 4.0 in case (b).
• README, Starvation round item 2, saw the symptom ('one gap that expired and re-armed used up Asia + London + pre-market') and returned the slot; the loop itself is still there and is now uncapped.

**Proposed change.** 1. f_candidates (2128): rename the parameter to `e0` and add as first line `entry = d == 1 ? math.max(e0, close) : math.min(e0, close)` (a target must lie beyond the price as well as beyond the entry; no other line changes).
2. f_lifeStep: delete the branch 1805-1807. lifecycle-2 picks the targets again at the fill, so nothing else is needed. Only if lifecycle-2 is NOT taken, put this in front of the `if bar_index - L.bar > pendingBars` chain instead (the plan stays armed, the print's extreme becomes TP1):
`if n > 0 and (d == 1 ? high >= array.get(L.tps, 0) : low <= array.get(L.tps, 0))`
`    ext = d == 1 ? high : low`
`    while array.size(L.tps) > 0 and (d == 1 ? array.get(L.tps, 0) < ext + tpSepR * L.R : array.get(L.tps, 0) > ext - tpSepR * L.R)`
`        array.shift(L.tps)`
`    array.unshift(L.tps, ext)`
3. Keep the protection the old rule gave when the opposite pool is raided. 1962: add `flip = st.swDir == -st.plDir and st.reactOK`; 1963: `stale = k == 0 and st.plState == 1 and (deeper or flip or (st.plModel == "OTE Retest" and …))`; 1988: `res := deeper ? "Expired · deeper sweep before entry" : flip ? "Expired · opposite sweep" : "Expired · leg extended"`.
4. 2517: add `sh.nPlans -= 1` under `sh.state := 0`.
5. The same idea re-armed after an unfilled expiry is not a new idea. Before `if st.plState == 1` (2518): `rearm = st.plState == 5 and str.startswith(st.lastResult, "Expired") and st.plDir == d and st.plModel == model and st.plEntry == entry`; 2544 -> `st.nPlans += rearm ? 0 : 1` and `st.nExp -= rearm ? 1 : 0`; 2557 -> `newPlan := not rearm`.

**Effect on signals.** NEW IDEA alerts per setup fall from about 5-13 to 1, and 'Saved · N ideas', 'exp' and 'Filtered · N' shrink to distinct setups (the extra 'signals' were repeats of one zone). Real fills: unchanged to slightly up (26.8 % -> 28.8 % of armed setups in the replay), because a retest bar whose high is still above the provisional TP1 now fills instead of expiring the plan.

**Effect on win rate.** None by construction. Indirect: the two stats rows and the tag list stop being diluted by same-setup repeats, so 30-40 decided ideas mean 30-40 setups.

**Risk.** A pending plan now survives a leg extension (today the expiry and re-arm recompute its targets; lifecycle-2 does that at the fill, the stand-alone variant in place). The stand-alone variant measures +133 proxy / +1 scope instead of +47 / -1. The opposite-sweep expiry adds one result string. A silent re-arm suppresses the alert of a zone that re-arms after 20 bars at the same entry (intended). Compile risk low: one branch deleted, two ternaries, two bools; no alert text is renamed.

**Verifier (confirmed).** Verified in the code and in last round's diff (the slot return at 1916-1917 and `beyond >= 0` at 2049 are both new). Trace, 1m, ATR 10, wick 0, gap 13/20: bar N (close 32, leg high 34) saves entry 16.5, stop -2.5, R 19, pending, plTouched false. Bar N+1: f_lifeStep reaches 1805 before the touch branch, high >= TP1, f_planEnd(5) returns the slot and resets f.used (1943-1944); saveSlot is false on this bar only and a shadow starts ('same bar as the last result'). Bar N+2: f_pickFvgRetest returns the same gap, the gates pass as on N, st.nPlans += 1, NEW IDEA fires. Both routes hold: (a) any level between entry and price (a VP level, a pivot or session high still inside its 3-bar sweep window, or the rotation's own POC through `pri` 2462-2465, which bypasses f_candidates); (b) TP1 = st.legExt, beaten by any new high, which is the normal bar after a gap confirms. mc2.py reproduces 12.7 and 4.8 alerts per setup. Change checked item by item: with 1805-1807 gone no expiry re-arms every second bar ('no activation' once per zone, a zone failure kills the gap, deeper / flip change the context); `rearm` compares two identical expressions, so the float equality holds; `flip` is weaker than what happens today (a sweep bar that takes the leg high expires the plan at once and the flipped dirNow blocks the re-arm), so it costs no fills; the 2517 fix is right. Measured +47 proxy, -1 scope. Two notes. The simple form is only safe together with the re-pick at the fill of lifecycle-2; without it a confirming bar that closes above the old TP1 activates with TP1 behind price, and the stand-alone variant (+133 / +1) can leave a single target below 1 R after its shift. Item 1 does not reach the `pri` slots, so a Value-Rotation FVG plan can still list a TP1 below the price in the alert (cosmetic once the branch is gone; +20 proxy to test math.max(entry, close) at 2462 / 2464).

### lifecycle-2 · A confirmation fill is booked at the limit price it never traded at
- kind: measure · confidence: high · proxy delta: 79 · scope delta: 3 · verifier: modified

**Claim.** With 'Pending entry needs a close back beyond the entry' on (default), a plan activates at a close above the zone but keeps the 50 % level as its entry, its R and its target basis. The Decision row tells the reader to rest a limit there; the stats count only the touches that later closed back, at the limit price, and a touch that runs to the stop is 'Expired', not a loss. The displayed rate is reachable only by buying the confirming close, which is a different trade from the one the panel prices (hypothesis e: confirmed).

**Evidence.** • 1792 `held = … close > math.max(L.entry + confirmDistAtr * atrRisk, nz(L.zTop, L.entry))`; activation 1816-1819 sets `L.state := 2` and leaves `L.entry`, `L.R` and `L.tps` as saved.
• 1808-1810: a stop before activation is `endState := useFill and confirmFill ? 5 : 4` -> 'Expired · stop swept before entry', counted under exp (1929) with the slot returned (1916), although the stop cannot be reached without trading through the entry.
• 2852 tells the reader `"GO · limit " + … + " at " + f_price(st.plEntry) + " · wait for the fill"`; the alert (2913) prints the same entry. gen_strategy.py: 'Enters at the close of the bar on which a plan becomes ACTIVE' - the Stats row and the Strategy Tester already measure two different trades.
• README example (wick 0, gap 25 / 32, entry 28.5, stop -2.5, TP1 = leg high 60, shown as 1.02 R): the confirming close is above 32, typically 34-35 -> real risk 37, real reward 25-26 = 0.7 R. Tight case (entry 8, gap 6 / 10, stop -2.5, TP1 14 shown as 0.57 R, close 11.5): real risk 14, real reward 2.5.
• Driftless-walk replay of the current rules, no edge by construction (mc.py): the README example shows win 60.6 % against a target labelled 1.02 R (reads as +0.22 R per trade; the no-edge rate from the real fill is 61.3 %); a resting limit at 28.5 wins 49.2 % on twice as many trades. The tight case shows 85 % at '0.57 R' and loses 1 point per trade after a 1-point cost.

**Proposed change.** 1. Move f_candidates, f_tpOk and f_pickTargets (2128-2194) unchanged to just above the 'Plan management' banner (1732); everything they read is declared earlier (sessions 684, pivs 842, st 912, vpRoles 1180, fvgs 1558, the ⑧ inputs).
2. f_lifeStep, replace 1816-1819 with:
`if L.confirmN >= (useFill ? confirmBars : 1)`
`    nt = L.tps`
`    if useFill and confirmFill`
`        [cA, cB] = f_candidates(d, close)`
`        nt := f_pickTargets(d, close, math.abs(close - L.sl), array.new<float>(), cA, cB)`
`    if array.size(nt) > 0`
`        L.tps := nt`
`        L.entry := useFill and confirmFill ? close : L.entry`
`        L.R := math.abs(L.entry - L.sl)`
`        L.state := 2`
`        L.bar := bar_index`
`        activated := true`
`    else`
`        L.confirmN := 0`
(no paying target from this close = no fill, the plan stays pending).
3. Lifecycle loop, after 1996 `st.plEntry := pl.entry`: add `st.plTps := pl.tps`.
4. README: the entry of a retest plan is the close back beyond the zone; the 50 % level is how deep the retest must reach. Decision row and alert wording belong to the decision lens. With the input off (touch fills) nothing changes: 1809 already books a stop before activation as a loss.

**Effect on signals.** Saved ideas unchanged. Fills about -5 to -15 %: a confirming close from which no liquidity target pays 'TP1 minimum' any more does not fill (in the README example the leg high stops paying once the close is above 39.2; gaps in the upper third of the leg are the ones affected).

**Effect on win rate.** Displayed: the cheapest wins (TP1 a few points from the real entry) go, expect -0 to -5 points on the row; in the no-edge replay of the proposed rules win and base agree (56.2 % vs 56.5 %) instead of 60.6 % shown against a '1.02 R' target. Realized: the same trades for the reader who waited for the close, but the R multiples, the breakeven level (1842 `L.sl := L.entry`) and the drawn entry are now his.

**Risk.** Moves three functions (order only; the use-before-definition scanner is clean on the patched copy). Targets on the chart can differ from those in the NEW IDEA alert once the plan is active. The rotation priority slots (2458-2465) and the ATR-fallback rule (2468) are not re-applied at the fill. Without lifecycle-7 a fill needs a liquidity or VP level at 1 R or more beyond the close. The Decision wording must change with it, otherwise a reader resting a limit still takes fills no row counts. A variant that keeps the saved targets and only drops the ones without room costs the same (+73 / +2 measured) and is weaker.

**Verifier (modified).** Mechanism confirmed: 1791-1792 and 1814-1819 activate on a close above the zone and keep L.entry, L.R and L.tps; 1808-1810 books a stop before the confirmation as 'Expired'; 2852 and 2913 quote the limit price; gen_strategy.py enters at the activation close. mc.py reproduced (60.6 % shown against a '1.02 R' target, a resting limit wins 49.2 % on twice the trades). The code is sound on paper: everything the three moved functions read is declared above 1732, the use-before-definition scan is clean, +79 proxy / +3 scopes measured, shadows take the same path. Four things do not hold. (1) The fill estimate: mc3.py only tests 'the leg high still pays 0.5 R' and leaves out 'last target >= 1 R'. My replay of the full proposed rules (/tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/verify-lifecycle/fill_mc.py and fill_mc2.py, same walk, the leg high and its extensions as the only liquidity): lifecycle-2 alone cuts fills by 60-98 % (README example 29 % to 6 % of armed setups); with lifecycle-7, -1 % to -12 % for gaps whose top lies below about 57 % of the leg and -37 % to -61 % above that; with lifecycle-4 on top, +37 % to +57 % and -11 % to -36 %. The no-edge displayed rate goes from 56-75 % to 56-64 %, so the row can fall by more than the stated 0-5 points. (2) The save gate still measures targets and R from the limit price (2466-2467): a zone that cannot pay from any close above it is still alerted and holds the single plan slot (replaceOK 2484) until it expires. (3) 2531 counts the save bar's own trade through the entry. The inversion candle of an 'IFVG Close · pending' plan trades through the whole zone, so the plan goes ACTIVE on the next close with no retest (IFVG 110/116, inversion bar low 107, close 120: touched at save; next close 123: ACTIVE, booked at 113 today). Booked at the close this becomes a 29.5-point-risk chase one bar after the inversion, the entry README reason 4 removed. (4) Nobody is told at the confirming close: the only alert is NEW IDEA with the limit price. For the record, the zero-token alternative is confirmFill off by default (touch fills): 'GO · limit' becomes literally true and fills about double, but the row drops about ten points by geometry.

**Verifier's corrected change.** Keep the three proposed steps: move f_candidates / f_tpOk / f_pickTargets above the 'Plan management' banner; at the confirming close re-pick with entry = close and R = |close - L.sl|, no paying target means `L.confirmN := 0` and the plan stays pending; `st.plTps := pl.tps` after 1996. Add: (a) 2531 becomes `st.plTouched := false` (a touch counts only after the idea is published, the rule the shadows already follow at 1867; -15 proxy). (b) Save gate on the fill geometry, replacing 2466-2467: `eT = liveNow or not confirmFill or na(zTop) ? entry : d == 1 ? math.max(entry + confirmDistAtr * atrRisk, zTop) : math.min(entry - confirmDistAtr * atrRisk, zBot)`, then `[poolA, poolB] = f_candidates(d, eT)` and `tps = f_pickTargets(d, eT, math.abs(eT - sl), pri, poolA, poolB)` (+44 proxy, 0 scopes); a zone that cannot pay from its own near edge then reads 'NO · no target within reach' instead of a NEW IDEA that can only expire, and no fill is lost because the test at any later close is stricter. (c) Ship only together with lifecycle-7 and lifecycle-1, and with one new alert on the activation bar: `if drawPlanNow and not newPlan and st.plState == 2` then alert('ENTRY · G2S …' with the booked entry, stop and TP1, alert.freq_once_per_bar_close), measured +104 proxy / +1 scope, NEW IDEA text untouched; the pending Decision row must say 'buy the close back above the zone'. (d) README: the entry of a retest plan is the close back beyond the zone; state the fill effect as measured above, not -5 to -15 %. Measured for steps 1-3 plus (a) and (b): +108 proxy, +3 scopes, scanner clean.

### lifecycle-3 · VP Retest books the VP level as entry after the bar has left it; TP1 can already be behind price
- kind: defect · confidence: high · proxy delta: -12 · scope delta: 0 · verifier: confirmed

**Claim.** VP Retest is saved live at once with the VP level as its entry, on a bar that has already closed away from that level. Targets are filtered against the level, so TP1 can sit below the close and is credited on the next bar: a win for a trade nobody could take.

**Evidence.** • 1239-1244: the model exists only once the bar has closed (`retest = d == 1 ? (low <= L and close > L) : …`).
• 2422 `entry := model == "VP Hold" ? close : L0`, 2425 `liveNow := true`; targets are tested against the entry (2135, 2160); hits are counted from the next bar (1831-1833).
• Example, 1m, ATR 10: OV VAL 100, bar low 96, close 108. Stop 96 - 2.5 = 93.5, R 6.5, TP1 from 103.25: a DEV POC at 105 is TP1 (0.77 R) while price is 108. Alert: 'Entry 100 … ACTIVE'. Next bar: high >= 105 -> TP1 ✓. The Filtered row does the same (shadows run the same code).

**Proposed change.** 2422 -> `entry := close` (VP Hold already does this). With lifecycle-1 item 1 the targets then lie beyond the close. README line 77 'VP Retest uses the level' -> both VP models enter at the confirming close.

**Effect on signals.** Fewer VP Retest ideas: R is measured from the close, so a retest bar that closes far from the level loses its near targets or fails 'last target ≥ 1 R'. Rough guess -20 to -40 % of VP Retests; the VP context stays alive for a later hold (2501-2503).

**Effect on win rate.** Displayed falls by the phantom wins of this model (share unknown: every VP Retest whose bar closed beyond a level 0.5 R above the VP level). Realized: unchanged, they were never tradable.

**Risk.** No compile risk (tokens removed). A reader who rests a limit at the level before the retest gets a better price than booked, and also the fills that never close back, which no row counts.

**Verifier (confirmed).** Checked 1239-1244, 2417-2425, 2458-2467 and 1822-1836. Trace, 1m, ATR 10: OV VAL 100, retest bar low 96, close 108. The model exists only at the close, entry := L0 = 100, liveNow, stop min(96, 100) - 2.5 = 93.5, R 6.5, the 0.5 ATR floor passes (6.5 >= 5). A level at 105 passes f_tpOk (5 >= 3.25) and sorts first, whether it comes from the pool or from the rotation's own POC in `pri`; the alert reads 'Entry 100 … ACTIVE' with price at 108; the next bar's high is >= 105, plHit = 1, a counted win. A second route the auditor did not list: a pivot or session high the retest bar itself closed through stays a candidate for two more bars (813-819, 892-893). With `entry := close`: R 14.5, targets from 115.25, and the `pri` tests at 2462 / 2464 are fixed by the same line because they compare against entry. The lost ideas were never tradable at the booked price. -12 proxy measured. README line 77 must change.

### lifecycle-4 · A fill needs a wick to the 50 % level although the trade is taken at the close above the zone
- kind: signals · confidence: medium · proxy delta: 22 · scope delta: 0 · verifier: confirmed

**Claim.** The script's own 'respected ✓' test and the checklist need only a trade into the gap and a close outside it. The plan needs the wick to reach the 50 % level, so a shallow retest is marked respected on the chart while the plan stays unfilled and expires.

**Evidence.** • 1791 `L.touched := L.touched or (d == 1 ? low <= L.entry : high >= L.entry)` with the entry at 50 % (default at 177).
• f_respectPass 1698: `low <= f.top and close > f.top and low > f.bottom and low[1] > f.top`.
• Checklist, Continuation model step 5: 'Did candle close outside, respecting the FVG? Once confirmed, that's your entry area'.
• Gap 25 / 32: a bar with low 30.5 and close 35 is the checklist's entry and gets the ✓; the plan needs 28.5.
• Driftless-walk replay (mc2.py, mc3.py): 28.9 % of armed setups fill with the 50 % touch, 46.2 % with a tap of the near edge; the mean fill price is the same (34.9), because the fill is the close above the zone either way.

**Proposed change.** 1791 -> `L.touched := L.touched or (d == 1 ? low <= (confirmFill ? nz(L.zTop, L.entry) : L.entry) : high >= (confirmFill ? nz(L.zBot, L.entry) : L.entry))`. Only together with lifecycle-2: a tap must never be booked at a 50 % level that did not trade. 2531 (touch on the save bar) stays against the entry, so the gap's own third candle cannot count as the retest. With the input off (touch fills) the test is unchanged.

**Effect on signals.** Fills +30 to +60 % (mechanics: 28.9 % -> 46.2 % of armed setups); saved ideas unchanged, 'exp' falls.

**Effect on win rate.** Neutral by geometry once lifecycle-2 books the close (same fill prices, same stop and targets). Market effect unknown: a shallow retest is the stronger tape but leaves less room, which lifecycle-2 checks.

**Risk.** A one-tick tap is a fill; if the first weeks show weak fills, require a quarter of the gap (`zTop - 0.25 * (zTop - zBot)`). More live plans keep the one-plan slot busy more often. No compile risk (one expression).

**Verifier (confirmed).** Checked 1791-1792, 1698, 2531 and checklist step 5 of the Continuation model. Trace, gap 25/32: a bar with low 30.5 and close 35 gets resp += 1 (the ✓ is drawn) while L.touched stays false (30.5 > 28.5) and the plan expires after 20 bars. mc2.py / mc3.py reproduced (28.9 % to 46.2 % of armed setups, mean fill 34.9 both ways). My replay with the full target rules gives +28 % to +64 % fills across six geometries at the same no-edge rate (56.3 % against 55.5 %, base 56.2 %), so by geometry it does not move the win rate. Valid only with lifecycle-2, as the auditor says: booked at a 50 % level that never traded it would be a phantom fill. nz(L.zTop, L.entry) / nz(L.zBot, L.entry) is the near edge for FVG, IFVG, breaker and OTE zones in both directions. Two things to state in the README: for OTE the tap is the 62 % line (zTop = o62), so that plan fills on a pullback that reaches the band's edge and closes back above it; and with the 2531 correction in lifecycle-2 the touch can only come after the save. +22 proxy measured.

### lifecycle-5 · TP1 has no ceiling in R: tight-stop ideas need 2-3 R before the first win
- kind: winrate · confidence: medium · proxy delta: 50 · scope delta: 2 · verifier: modified

**Claim.** TP1 has a floor (0.5 R) but any level up to 8 ATR qualifies. OTE entries and gaps close to the wick, the tight-stop ideas last round let in, have their first target at 2-3 R, where TP1-before-stop is 25-33 % with no edge at all. Hypothesis b: confirmed.

**Evidence.** • 2160: `math.abs(p - entry) >= minTp1R * R and math.abs(p - entry) <= maxTpAtr * atr` - no upper bound in R.
• OTE (2398 `entry := o705`, stop at the wick): R ≈ 0.295 × leg + buffer, leg high 0.705 × leg away. Leg 60: R 20.2, TP1 42.3 = 2.1 R -> 32 %.
• Gap at the wick: entry 8, stop -2.5 (R 10.5), leg high 40 = 3.05 R -> 24.7 %.
• Checklist: 'Are you targeting at least 1R minimum?' and 'Move stop to breakeven: After 1R is achieved'.

**Proposed change.** f_pickTargets, after the 'last target' test (2192-2193) and before the final `tps`:
`if array.size(tps) > 0 and math.abs(array.get(tps, 0) - entry) > 1.5 * R`
`    if array.size(tps) > 2`
`        array.pop(tps)`
`    array.unshift(tps, d == 1 ? entry + R : entry - R)`
The liquidity targets follow as TP2 / TP3; the tab reads 'TP1 1R' by itself (2279). With lifecycle-2 the same function runs at the fill, so the partial is 1 R of the real risk. README: when no liquidity lies within 1.5 R, TP1 is a 1 R partial.

**Effect on signals.** None.

**Effect on win rate.** By construction: the affected ideas go from 25-33 % to 50 % before any edge. If a third of the saved ideas are of that kind the row gains about 6-8 points. It is realizable (a third off at a drawn level, stop to entry), and the base column of lifecycle-8 moves with it, so it cannot pass for edge.

**Risk.** It changes what a win means for those ideas (first milestone at 1 R instead of 2-3 R); the README must say so. With 'Breakeven · After TP1' the runner is scratched more often, so TP3 % falls. The ATR-fallback loop (2468) drops it when that option is on. A 'separation' input above 0.5 R would be violated.

**Verifier (modified).** Mechanism confirmed: 2160 has no ceiling in R. OTE (2398-2403, stop at the wick) puts the leg high at 42.3 / 20.2 = 2.1 R for a 60-point leg; a gap at the wick (entry 8, R 10.5, leg high 40) at 3.05 R; no-edge 32 % and 25 %. The insertion compiles on paper (the function still ends on a plain `tps`, the size test guards array.get under v6 lazy evaluation, +50 / +2 measured). It is not a re-label: with breakeven after TP1 the paths that reach +1 R and come back end with +1 R on the part taken off instead of -1 R, and a trader can do exactly that. The rise of the row is still by construction (50 % no-edge for those ideas), as the proposal says. Two dependencies are missing. (1) With today's rule at 1805 the synthetic TP1 kills the ideas it is meant for: entry 8, R 10.5, partial at 18.5 while price is at 30; the next bar's high is >= 18.5, 'Expired · target first', re-armed, expired again (the lifecycle-1 loop). (2) With the fill still booked at the limit the partial sits a few points from the real fill: confirming close 13, 5.5 points to the partial, 15.5 to the stop, 74 % no-edge booked as +1 R. So it is acceptable only after lifecycle-1 and lifecycle-2, and it needs a price test so a pending plan's alert never lists a TP1 behind the market.

**Verifier's corrected change.** Same place in f_pickTargets (after the last-target test, before the final `tps`), with a price test:
`p1R = d == 1 ? entry + R : entry - R`
`if array.size(tps) > 0 and math.abs(array.get(tps, 0) - entry) > 1.5 * R and (d == 1 ? p1R > close : p1R < close)`
`    if array.size(tps) > 2`
`        array.pop(tps)`
`    array.unshift(tps, p1R)`
At the fill (entry = close under lifecycle-2) the test is always true, so the partial is 1 R of the real risk; at save it keeps a partial that lies behind the price out of the list. Ship only together with lifecycle-1 (branch 1805-1807 gone) and lifecycle-2 (targets re-picked at the real fill). README: when no liquidity lies within 1.5 R, TP1 is a 1 R partial; the row rises by construction for those ideas and is not comparable with earlier rows. Measured +67 proxy, +2 scopes.

### lifecycle-6 · Minimum risk: refuse below 0.5 chart ATR, accept 3-6 points just above it
- kind: both · confidence: medium · proxy delta: 5 · scope delta: 0 · verifier: confirmed

**Claim.** A stop is refused below 0.5 chart ATR and accepted just above it: 5 points on 1m in New York, 2-3 overnight, with TP1 from 2.5 or 1.5 points. That is inside one bar's noise and, on IG, inside the spread; and the refusal throws away the best-located VP Holds. Hypothesis c: confirmed, but the floor should widen the stop, not skip the idea.

**Evidence.** • 2431 / 2454: `… or math.abs(entry - sl0) < 0.5 * atr or …` -> 'NO · no structural stop'; 2433-2435 also resets the hold (`st.vpModel := ""`, `st.holdCount := 0`).
• `atrRisk` (325, the 5-minute ATR on a 1m chart) is used only at 1792 and 2377.
• Overnight 1m, ATR 4, IG spread 2: wick 0, gap 1 / 3, entry 2, buffer 1 -> stop -1, R 3: accepted, TP1 from 1.5 points. Bought at the confirming close 3.5 plus half a spread, a 1 R target at 5 pays 0.5 and the stop costs 5.5. Replay (mc.py, case C): 77 % displayed, 61 % realized, -2 points per trade.
• 1m New York, ATR 10: gap 3 / 7 on the sweep candle, entry 5, stop -2.5, R 7.5, TP1 from 3.75 points; NQ costs of 0.5-0.75 are 13-20 % of that target.
• VP Hold: VAL 100, closes 101.2 / 101.8 / 102.2, lows above 100 -> stop 97.5, distance 4.7 < 5 -> refused, and the three closes must be earned again, farther from the level.

**Proposed change.** 2431 and 2454: delete the clause `or math.abs(entry - sl0) < 0.5 * atr` / `or math.abs(entry - sl) < 0.5 * atr`. After the ATR-fallback line 2456 add `sl := d == 1 ? math.min(sl, entry - 0.5 * atrRisk) : math.max(sl, entry + 0.5 * atrRisk)`. Tooltips 186 and 203: drop '< 0.5 ATR' (186: 'Off (default): stop missing or > 'Max stop' skips the idea (too tight is widened). On: ATR stop replaces it.'). Minimum risk becomes half a 5-minute ATR on 1m (about 12 points in New York, 4-6 overnight) and stays half the chart ATR from 5m up; the stop is still beyond the wick or the VP level, only farther.

**Effect on signals.** Slightly more: no idea is refused for a tight stop any more (VP Holds that close within 0.25 ATR of the level, gaps whose 50 % sits within 0.25 ATR of the wick). Guess +5 to +10 % of VP-led candidates, few price-action ones.

**Effect on win rate.** Up for the tightest ideas on 1m: a retest of the wick by a few points no longer takes the stop, and the same target is nearer in R (R 7.5 -> 12.5 with TP1 15 points away: no-edge rate 33 % -> 45 %). Realized: the spread's share of R roughly halves.

**Risk.** It resembles the Review-round rule that the Win-rate round reverted, but is not that rule: that one put every floor and buffer on the 5-minute ATR and refused tighter stops; this is a minimum by widening, buffers and the 4 ATR cap stay in chart units, and the README example is untouched (31 > 12.5). A larger R makes 'TP1 minimum' and 'last target ≥ 1 R' harder in points, so a few plans lose near targets (lifecycle-7 supplies the far one). ATR-stop users get at least half a 5-minute ATR. With the two tooltip trims the proxy delta is -5.

**Verifier (confirmed).** Checked 2429-2457, f_structStop 2100-2126 and 324-325 (atrRisk is read only at 1792 and 2377). Trace, 1m, ATR 10, 5m ATR 25. Wick 0, gap 3/7, entry 5: sl0 -2.5, 7.5 >= 5, accepted today with R 7.5. VP Hold at VAL 100 with closes 101.2 / 101.8 / 102.2: sl0 97.5, 4.7 < 5, noStruct, and 2433-2435 clears the hold. After the change both are saved with R 12.5 (stops -7.5 and 89.7); the wrong-side test stays, and half a 5-minute ATR is normally far under the 4 ATR cap. mc.py case C reproduced (77 % shown, 61 % realized at a 2-point spread). +5 proxy measured. Notes for the README. The un-refused band is narrow (a VP Hold must close 0.1-0.25 ATR from the level with no wick through it); the real content is that every 1m stop between 0.5 and 1.25 chart ATR, 'most 1m displacement gaps' in last round's own words, is widened to about 12.5 points, which takes back last round's 'tighter stops that pay more R' on 1m before the trader has reported on it. It is not the reverted Review-round rule (that one refused, and its 38-point floor produced the 4.3 R targets). The effect on the row is mixed by construction: up where the first target stays the same, down where a near target now falls under 0.5 R and a farther one replaces it. The larger R makes 'last target >= 1 R' harder in points, so take it with lifecycle-7. Line 79 of the README, the comment at 2099 and tooltips 186 / 203 must follow.

### lifecycle-7 · The checklist's 1.272 / 1.618 extension targets are missing, so standard retests die as 'no target within reach'
- kind: both · confidence: medium · proxy delta: 28 · scope delta: 0 · verifier: modified

**Claim.** A plan needs one target at 1 R or more, but the only target the idea itself provides is the leg extreme (the checklist's 1.0). Whenever the gap's 50 % sits above about 48 % of the leg, the leg high pays less than 1 R and the plan dies unless some unrelated level happens to lie farther out. These candidates are not shadowed either, so neither stats row shows them.

**Evidence.** • 2192-2193: `if array.size(tps) > 0 and math.abs(array.get(tps, array.size(tps) - 1) - entry) < minLastR * R` -> `array.clear(tps)`; 2485 `canSave = … and array.size(tps) > 0`; 2510 needs `array.size(tps) > 0` for a shadow too.
• 2149-2150 pushes only `st.legExt`.
• Checklist, both models: 'Final TP at: 1.0 / 1.272 / 1.618 Fib extensions'.
• The leg high pays 1 R only if entry - wick ≤ (leg - buffer) / 2. README example: leg 60, entry 28.5, R 31, leg high 31.5 away - it passes by half a point; with a leg of 59, or the gap one point higher, it is refused. Even some entries that earn the 'Discount entry' point (≥ 50 % retrace, 2225) fail.

**Proposed change.** f_candidates, inside the existing `if st.swDir == d and not na(st.legExt) and …` block, after `array.push(pool, st.legExt)` (2150):
`array.push(poolB, st.legExt + 0.272 * (st.legExt - st.swExt))`
`array.push(poolB, st.legExt + 0.618 * (st.legExt - st.swExt))`
(the sign of `legExt - swExt` gives the direction). In poolB they only fill slots the liquidity pool leaves empty and do not count for 'Targets need a liquidity / VP level', so the leg high or another real level must still be a target.

**Effect on signals.** More saved ideas: every standard retest whose leg high pays 0.5-1 R and has no other level between 1 R and 8 ATR. Share unknown without the chart (the Decision row names it: 'NO · no target within reach'); plausibly 10-30 % of complete candidates, more in thin overnight tape.

**Effect on win rate.** The added ideas have TP1 = the leg high at 0.5-1 R (no-edge rate 50-67 %), so the row drifts up by composition; honest, the target is the first opposing liquidity.

**Risk.** An extension is a projection, not a pool; that is why it stays in poolB. The far one is ignored beyond 8 ATR. It opens a door that was closed by accident rather than by intent, so check the first 30 decided ideas against the base column. No compile risk (two pushes in an existing block).

**Verifier (modified).** Mechanism confirmed: 2192-2193 clears the list when the last target pays under 1 R, 2149-2150 offers only st.legExt, and 2485 / 2510 need a target for the plan and for the shadow, so these candidates appear in neither row. The README example passes by half a point (31.5 against R 31); a 59-point leg fails. The checklist lists 1.0 / 1.272 / 1.618 for both models. The two pushes are right in both directions (the sign of legExt - swExt; swExt is never na while swDir = d), stay out of the liquidity count (poolB, nLiq is taken before it) and are cut by the 8 ATR limit; +28 proxy measured. Missing condition: the ideas it admits are exactly those whose leg high pays 0.5-1 R from the 50 % level, and with today's booking they fill at a close above the zone with that high a few points away. Example: leg 50, gap 25/32, entry 28.5, R 31, refused today, saved with extensions at 63.6 and 80.9; fill at a close of 34.5 leaves 15.5 points to TP1 and 37 to the stop, 70 % no-edge, booked as a 0.69 R win. Shipped without lifecycle-2 it raises the row by geometry alone. With lifecycle-2 the same idea fills only from a close of at most 0.667 × leg - buffer / 3 (32.5 here), so part of the 'more saved ideas' cannot fill; the save gate in my lifecycle-2 correction keeps those from being alerted.

**Verifier's corrected change.** The two pushes exactly as proposed, inside the existing legExt block of f_candidates:
`array.push(poolB, st.legExt + 0.272 * (st.legExt - st.swExt))`
`array.push(poolB, st.legExt + 0.618 * (st.legExt - st.swExt))`
Ship only together with lifecycle-2 (fill booked at the confirming close, targets re-picked there, save gate measured from the zone's near edge). State the effect as: more saved ideas where the 50 % level sits between about 48 % and 58 % of the leg; ideas higher in the leg are saved only once the leg has extended.

### lifecycle-8 · The placebo control is low by construction; replace it with each idea's exact no-edge rate
- kind: measure · confidence: high · proxy delta: -200 · scope delta: -3 · verifier: confirmed

**Claim.** The control buys the save bar's close with the stop and target distances of the limit price, so its target lies beyond the plan's and its stop sits at the leg's normal retrace; only one runs at a time; controls of shadows and of pendings that never fill land in the Saved row. On a random walk Saved beats ctrl by about ten points. The no-edge rate of each decided idea follows from its geometry and costs nothing to keep.

**Evidence.** • f_ctStart 1892-1906: `if ct.state == 0`, `ct.entry := close`, `ct.sl := d == 1 ? close - R : close + R`, `ct.tps := array.from(d == 1 ? close + tpDist : close - tpDist)`; called at the save for shadows (2513) and saved plans (2535) with `math.abs(array.get(tps, 0) - entry)`; shown only in the Saved row (2850). `st.nCtrl` is never read.
• README example: the control buys 50 with stop 19 and target 81.5 (no-edge rate 31 / 62.5 = 49.6 %); the plan's fills start near 34 with the stop at -2.5 and the target at 60 (58-61 %). README line 144 says a gate 'that does not widen the Saved win rate over the control is noise', and line 174 tells the trader to judge the new stops 'against the ctrl column'.
• With the fill booked at the close (lifecycle-2) the no-edge rate is R / (R + TP1 distance); in the replay of the proposed rules win and base agree (56.2 % vs 56.5 %).

**Proposed change.** 1. Delete `var Life ct` (915), f_ctStart (1891-1906), its calls (2513, 2535) and the branch `else if k == 2 and es != 0` (2016-2019).
2. 1957-1959 -> `for k = 0 to 1`, `Life L = k == 0 ? pl : sh`, `run = k == 0 ? (st.plState == 1 or st.plState == 2) : (sh.state == 1 or sh.state == 2)`; 1990 -> `f_lifeStep(L)`; in f_lifeStep drop the `useFill` parameter with every `useFill and ` / `not useFill or ` (9 places) and write `if L.confirmN >= confirmBars` at 1816.
3. State: replace `nCtrl`, `nCtrlWin`, `nCtrlLoss` (626-628 and their initialisers in 912) by `float geoSum` (`geoSum = 0.0`); Life: add `float geoSum`.
4. f_planEnd, inside `if state != 6` after f_markIdea: `g = st.plR / (st.plR + math.abs(array.get(st.plTps, 0) - st.plEntry))`, then `st.geoSum += g` in the win branch and in the `state == 4` branch. f_shEnd: the same with `sh.R`, `sh.tps`, `sh.entry` and `sh.geoSum := nz(sh.geoSum) + g`.
5. 2850: `" · ctrl " + (…)` -> `" · base " + (decided > 0 ? str.tostring(math.round(100.0 * st.geoSum / decided)) + "%" : "–")`; 2849: append the same with `nz(sh.geoSum)` and `shDecided`. README: base = the win rate the stop and target distances give with no edge; win minus base is the edge.

**Effect on signals.** None.

**Effect on win rate.** None on trades. Both rows get their own yardstick: the trader's 67 % and 63 % can be read against the rate their geometry alone gives (about 59-60 % for a first target around 0.7 R of the real risk).

**Risk.** Exact only with lifecycle-2; without it, store the activation close in a Life field and use it for both distances. It is a driftless-walk bound: it ignores drift, costs (lifecycle-9) and the few stale exits. One Life object and one loop pass fewer, so compile risk is low, and it pays for most of the rest of this list.

**Verifier (confirmed).** Checked 1891-1906, 2513, 2535, 2016-2019 and 2850; st.nCtrl is only written. The control buys the save bar's close with the limit's distances: in the README example 31 / 62.5 = 49.6 % against 58-61 % for the plan's real fill, so Saved beats ctrl by about ten points with no edge. It also runs one at a time and counts the controls of shadows and of pendings that never fill in the Saved row. g = R / (R + T) is the gambler's-ruin probability and stays exact under 'After 1R or TP1' (P(win | decided) works out to R / (R + T) again). array.get(tps, 0) is safe: no plan or shadow is created with an empty list and f_planEnd(6) skips the block. Life.geoSum starts na and is read through nz. Dropping useFill is behaviour-neutral for the plan and the shadow, which both passed true. -200 proxy, -3 scopes measured. Caveats: exact only with lifecycle-2; timeouts bias it slightly because trades decided within 90 bars favour the nearer barrier; README lines 144 and 174 tell the trader to judge against ctrl and must be rewritten.

### lifecycle-9 · Costs are not modelled: on IG the stop is reached half a spread early, the target half a spread late
- kind: measure · confidence: medium · proxy delta: 174 · scope delta: 0 · verifier: confirmed

**Claim.** Stops and targets are tested on raw chart prices and the buffer bottoms out at 4 ticks / 0.25 ATR, about one point overnight. With risks of 3-7 points the realized rate is 8-16 points below the displayed one, and a retest of the wick to the tick is a stop the chart never shows.

**Evidence.** • 1808 / 1823: `(d == 1 ? low <= L.sl : high >= L.sl)`; 1832: `high >= array.get(L.tps, k)`.
• 2429: buffer = the larger of `slBufTicks * tick`, `slBufAtr * atr` and 4 % of the leg -> 1 point at ATR 4.
• Risk 7, target 6, spread 2 on a mid-price chart: 7 / 13 = 54 % displayed, 6 / 13 = 46 % realized. Risk 3 (mc.py, case C): 77 % displayed, 61 % realized, -2 points per trade. Risk 31 (README example), cost 1: -0.9 points per trade, about the cost itself.

**Proposed change.** 1. New input after 186: `costPts = input.float(0.0, "Costs (points)", minval = 0, step = 0.25, group = G7, tooltip = "Spread + slippage per trade in price points (IG US Tech ≈ 1–2, NQ ≈ 0.5). Stops, targets, stats allow for it.")`.
2. f_lifeStep: `hc = d * costPts / 2` after `n = …`; stop tests 1808 and 1823 -> `(d == 1 ? low <= L.sl + hc : high >= L.sl + hc)`; target test 1832 -> `(d == 1 ? high >= array.get(L.tps, k) + hc : low <= array.get(L.tps, k) + hc)`.
3. Buffer, 2429 and 2452: wrap the existing expression in `math.max(costPts, …)`.
4. With lifecycle-6: the floor becomes `math.max(0.5 * atrRisk, 4 * costPts)` (+8 proxy).

**Effect on signals.** None at the default 0. Set to 2 overnight on IG, the minimum risk is 8 points; nothing is refused (stops are widened) but the 1 R target is harder to find in very quiet tape.

**Effect on win rate.** Displayed falls to what the account sees once the input is set (about -1 point on a 30-point risk, -8 to -16 on 3-7 points); realized rises a little from the wider buffer and floor.

**Risk.** Does nothing until the trader sets it (README must say: IG 1-2, NQ 0.5); a default in points cannot be right for other symbols. Whether the IG chart plots mid or bid is unknown here; half on each side is the neutral assumption. One more input in the dialog, and the largest proxy cost on this list.

**Verifier (confirmed).** Checked 1808, 1823, 1832, 2429 and 2452. The sign convention is right in both directions (stop half a spread early, target half a spread late), and on a bid chart the same holds on average over longs and shorts. math.max is variadic in the v6 reference; the tooltip is 109 characters; +174 proxy measured. The arithmetic holds (risk 7, target 6, spread 2: 54 % shown, 46 % realized; mc.py case C 77 % against 61 %). At the default 0 nothing changes, so it serves neither objective until the trader sets it; it is the first item to drop if size or dialog clutter matters. Gaps to state: in touch-fill mode the touch of a resting limit is not shifted by the half spread; the base of lifecycle-8 ignores costs, so with the input set win minus base goes negative by the cost, which is correct but must be said in the README.

### lifecycle-10 · OTE plans: a floating-point tie decides whether a close below the 70.5 % level kills the plan
- kind: defect · confidence: high · proxy delta: 4 · scope delta: 0 · verifier: confirmed

**Claim.** The CE-downgrade test compares the entry with the zone's midpoint. For OTE the two are the same price computed two ways, and in about one plan in four they differ by one bit. Those plans get a 'downgrade' to the same price and then expire on any close below 70.5 %, while the others hold down to the 79 % level as the tooltip promises.

**Evidence.** • 2398-2401: `entry := o705`, zone `o62` / `o79`; 1793 `ceLvl = (L.zTop + L.zBot) / 2`.
• 1794: `… not L.ceHit and (d == 1 ? L.entry > ceLvl and low <= ceLvl : L.entry < ceLvl and high >= ceLvl)` -> `L.ceHit := true`; 1799 `ceFail = useFill and ceDowngrade and L.ceHit and (d == 1 ? close < ceLvl : close > ceLvl)` -> 'Expired · zone failed before entry'.
• ote_float.py, 200,000 tick-aligned legs at Nasdaq prices: `legExt - 0.705 * leg > ((legExt - 0.62 * leg) + (legExt - 0.79 * leg)) / 2` in 23.9 % of cases (12 % with a 0.1 tick). FVG and breaker entries are not affected: entry and midpoint are the same expression there.
• Tooltip 175: 'pullback to 62–79% of the leg holding the 79% level'. A touch bar that closes at 74 % is normal for a deep retest; a quarter of the plans die on it.

**Proposed change.** 1794: `(d == 1 ? L.entry > ceLvl + tick and low <= ceLvl : L.entry < ceLvl - tick and high >= ceLvl)` (a downgrade needs an entry really beyond the midpoint; `tick` is declared at 323).

**Effect on signals.** A few more OTE fills: roughly one OTE plan in four no longer expires when its touch bar closes inside the 70.5-79 % band.

**Effect on win rate.** None by geometry; removes a random rule.

**Risk.** None material: with the 'Near Edge' reference the entry is half a gap beyond the midpoint, far more than a tick.

**Verifier (confirmed).** ote_float.py reproduced (23.9 % at tick 0.25, 12.4 % at 0.1); Pine uses the same IEEE doubles and the script mirrors the expressions at 2390-2392 and 1793. FVG and breaker entries use the identical expression on both sides, so they tie exactly. Trace, long, leg 60: on the touch bar low <= o705 with the entry one bit above ceLvl sets ceHit (1794-1797); that bar or any later close below the 70.5 % level gives ceFail (1799, 1811-1813, 'Expired · zone failed before entry'), while the other plans hold down to o79 (1798) as tooltip 175 promises. `tick` is declared at 323. A 'Near Edge' entry sits half a gap (at least 0.15 ATR) beyond the midpoint, so the one-tick margin costs nothing there. +4 proxy measured.

**Missed by the auditor, per the verifier:**
- 2531: the save bar's own trade through the entry counts as the touch; for 'IFVG Close · pending' that bar is the inversion candle, so the saved plan goes ACTIVE on the next close with no retest and is booked at a 50 % level nobody could get after the alert, while its shadow starts untouched (1867); `st.plTouched := false` fixes it (-15 proxy).
- 1390 / 1353 feeding 1962-1963: a pending plan expires on any print one tick below the sweep wick although its stop sits a buffer beyond, while an active plan survives the same print; the second-sweep hammer that closes back above the zone is discarded and the idea must be re-earned from a new displacement, shift and gap (deliberate since the Review round, but a signals lever to decide on).
- f_lifeStep and the stale test (1962-1963) carry no time or context gate: a pending plan saved before 15:45, before a session open or before a two-sided 'Review' sweep (1324-1335 sets swDir = 2 without rebaseBar) still fills inside the quiet period that 2320-2325 enforces for saving only.
- gen_strategy.py: the strategy enters at the activation close but moves its stop to st.plEntry (the limit price) after TP1, so the Strategy Tester's breakeven sits half a gap or more below its own entry; lifecycle-2 repairs it as a side effect, and until then 'confirm in the Strategy Tester' in the README is off.
- With lifecycle-2 the 'Max stop' cap (2431) is no longer re-checked at the fill: R′ = close - stop can exceed 4 ATR + buffer when the confirming close is far above the zone and a far level still pays; the fill condition needs the same test.

**Auditor notes.** HYPOTHESES. (a) Confirmed in the code, limited in reach: f_tpOk (2160) silently skips any pool nearer than 0.5 R and f_pickTargets (2179-2181) takes the next one; nothing records what was skipped. But an untaken high between the entry and the leg high cannot exist (f_sesUpdate 813-820 and f_pivScan 892-893 mark or drop every level the leg traded through), so the skipped pool is a VP level inside the leg or, when the leg high itself is nearer than 0.5 R (entry in the top third of the leg), the leg high and the pools just above it. I propose no gate: it would cost signals for an unmeasured gain. (b) Confirmed -> lifecycle-5. (c) Confirmed -> lifecycle-6 (widen, do not skip) and lifecycle-9 (spread). A 3-6 point stop with a 2-3 point TP1 is not tradable: the displayed 67-85 % is the geometry, and after a 1-2 point cost it loses 1-2 points per trade. (d) Refuted as a win-rate lever: 'After TP1' cannot change TP1-before-stop (the stop moves only once the win is booked, 1840-1842); 'After 1R or TP1' acts only when TP1 is beyond 1 R and turns later losses and later wins alike into 'Breakeven · scratch' (1824-1825, counted under exp), which on a driftless walk leaves the displayed rate unchanged and shrinks the decided sample. Keep 'After TP1'; with lifecycle-5 the two modes nearly coincide. (e) Confirmed -> lifecycle-2.

WHAT THE TRADER'S 67 % / 63 % MEAN. With TP1 allowed at 0.5 R and fills taken above the zone, a first target around 0.7 R of the real risk gives about 59-60 % with no edge at all. The numbers on the screenshot are roughly what the geometry alone produces; lifecycle-2 and lifecycle-8 make that visible per row.

METHOD AND LIMITS. Nothing was compiled and no market data was used. The replays (mc.py, mc2.py, mc3.py) are driftless random walks built from sub-steps: they show what the bookkeeping and the geometry do without any edge, not how the market behaves; the magnitudes I quote for real charts (shares of ideas, fill changes) are estimates. Proxy and scope deltas were measured on private copies with the project's two helpers (base 47,519 / 521). All ten together: about +200 proxy and +1 scope (v_everything.pine, use-before-definition scanner clean); without lifecycle-9 about +25 proxy. Dependencies: lifecycle-2 carries the simple form of lifecycle-1 and is required by lifecycle-4 and lifecycle-8; lifecycle-7 keeps lifecycle-2 from starving fills of a 1 R target; item 4 of lifecycle-9 sits on lifecycle-6.

FILES (private scratch, nothing in the repository was changed): /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/lifecycle/apply.py and /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/lifecycle/combine.py (every change as an exact string replacement against base.pine, with the measurements), /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/lifecycle/mc.py, /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/lifecycle/mc2.py, /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/lifecycle/mc3.py, /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/lifecycle/ote_float.py, and the patched copies /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/lifecycle/v_everything.pine plus one v_p*.pine per change in the same folder. Source audited: /home/user/claude-code/g2s-compass/G2S_Compass.pine.

NEIGHBOUR LANES, one line each. decision: 'GO · limit … wait for the fill' (2852) and the absence of any alert at activation (alert only on newPlan, 2909-2913) contradict the confirmation fill. slot: a plan that has banked TP1 still blocks the slot until breakeven or the last target (saveSlot needs st.plState != 2). evidence: a shadow starts with `sh.touched := false` (1867) while a saved plan counts the save bar's touch (2531), and only the saved plan expires on a deeper sweep or leg extension (1963), so the two rows do not run the same lifecycle. defects: 'Retest must not fill the whole gap' is inert at the default 50 % entry (1801 requires entryRefIn == "Near Edge"), README line 93 says otherwise. diet: the stop is computed twice (2429-2431 and 2452-2454; computing it once measured -86 proxy), `Life.buf` / `st.plBuf` / the `buf` parameter of f_shStart are write-only (1866, 1978, 2530), and the comment at 325 is stale.

PROCESS NOTE. I ran one read-only `git status` in the repository by mistake, against the no-git rule (it printed nothing and changed nothing). No other git command was run and no repository file was edited.

---

## Lens: slot (6 findings, not verified)

### slot-1 · A plan that has banked TP1 keeps the only slot until TP3 or breakeven: let the runner hand the slot to the next qualified idea
- kind: signals · confidence: high · proxy delta: 111 · scope delta: 1 · verifier: unchecked

**Claim.** After TP1 a plan is a counted win whatever happens next (f_planEnd books nWin when plHit >= 1), yet it stays st.plState == 2 with no time limit: the 90-bar timeout applies only while TP1 has not printed. Every A candidate in that phase is refused as 'a plan is already active'; in a random-walk model that phase is 39-58 % of all the bars a filled plan holds the slot.

**Evidence.** L2325 `saveSlot = windowOK and not cooled and st.plState != 2 and (st.plState != 1 or replacePending) and (...)`. L1826 `else if L.hit == 0 and bar_index - L.bar > planMaxBars` (timeout only before TP1). L1837-1842: the plan ends only at `L.hit >= n` or at the stop, which L1842 moves to the entry (`L.sl := L.entry`). L1920 `if st.plHit >= 1` -> `st.nWin += 1`, tested before any end state. Checklist (cl3.txt): the discipline is 'Only trade 1 setup per session (unless another A+ appears)' and 'Move stop to breakeven ... when price reaches first liquidity zone', not one plan until TP3.
Worked example (README geometry: entry +28.5, stop -2.5, R 31 pt = 3.1 ATR at 1m ATR 10, TP1 1.0 R, last target 2.3 R; 20,000 driftless paths, bar sigma = ATR/1.6; sim_slot.py, path in notes): decision (TP1 / stop / stale) after 27 bars on average (median 21, p90 55); runner phase after TP1 35 bars on average (median 26, p90 73, p99 138); slot per filled plan 44 bars, 27 if the runner frees it. With the tighter stops of the last round (R 1.5-2 ATR) the runner share is 49-58 %. Clock time: 1m 35 min on average and 73 at p90; 5m 2 h 55 on average and 6 h at p90, longer than NY AM (30 five-minute bars). Candidate density: 6 + 108 = 114 complete A setups on the trader's loaded history (an undercount, see slot-3), roughly one per 25-90 bars in London / NY hours: about one A candidate refused per winning plan, 2-3 at p90.

**Proposed change.** (1) Above L2325 add `runner = replacePending and st.plState == 2 and st.plHit >= 1 and st.plBe`; in saveSlot replace `st.plState != 2` by `(st.plState != 2 or runner)`.
(2) After replaceOK (L2484) add `sameVp = st.plState == 2 and led == "VP-led" and st.plLed == "VP-led" and st.vpBar <= st.plBar` (VP Hold re-fires every bar on the cross the live plan was built on: L1245, L2554-2556; that cross is spent). Add `and not sameVp` to canSave (L2485); L2498 Slot tick -> `f_ck((st.plState != 2 or runner) and not sameVp and (st.plState != 1 or replacePending))`; L2499 first test -> `not saveSlot or sameVp ? (...)`; L2509 -> `dupShadow := sameVp or (...)`.
(3) Save branch, after L2518-2519 (`if st.plState == 1` -> f_planEnd(6, ...)) add a second plain if: `if st.plState == 2` -> `f_planEnd(4, "TP" + str.tostring(st.plHit) + " ✓ · runner closed for the next idea")`. No new state: state 4 with plHit >= 1 is the existing 'Breakeven · stopped at entry after TP1' path: nWin + 1, tag 'A ✓' (f_markIdea), no cooldown (set only in the loss branch), ideaCount kept (a taken setup; the new plan adds 1, so the session cap still binds), swUsed kept, plFvg.used stays true (L1943 frees states 5 / 6 only), nFull not incremented, f_vpReset() for a VP-led runner as at any VP-led end. Drawings: f_planFreeze(), then the new plan's f_planDraw() starts with f_planClear() on the same bar, so nothing is left; one NEW IDEA alert (newPlan) as today.
(4) gen_strategy.py close line -> `if strategy.position_size != 0 and (st.plState != 2 or btPlanBar != st.plBar)`: the runner is flattened at the hand-over close; a takeover plan that is live on that bar (VP-led) is entered by the existing entry line one bar later.
(5) L226 tooltip, 108 chars: 'Lunch: midday VA cross not recorded. Replace: stronger setup replaces a pending plan; TP1 runner frees slot.' README 'Plan lifecycle'. The Original preset keeps the old behaviour (replacePending false).
Option if TP3 % must stay comparable: fold the three identical Life.new(...) constructors (L913-915) into f_newLife(), add `var Life rn = f_newLife()`, run the lifecycle loop `for k = 0 to 3` with `Life L = k == 0 ? pl : k == 1 ? sh : k == 2 ? ct : rn` and `... : L.state == 2`, copy dir / entry / sl / tps / hit / bar / R (state 2, be true) into rn before the f_planEnd(4, ...) call, and add a last branch `else if es != 0` -> `st.nFull += es == 3 ? 1 : 0`, `rn.state := 0`. Measured 47,555 / 524 for this variant against 47,630 / 522 without it; the strategy build cannot follow it (it flattens the runner).

**Effect on signals.** Up. Slot time per filled plan falls from 44 to 27 bars in the model (+60 % capacity). Expect roughly +15-30 % saved ideas on 1m in London / NY hours and more on 5m, where one winner now outlasts a session; bounded by the cap of 2 per session (A+ 3).

**Effect on win rate.** None through bookkeeping: the released plan is booked exactly as at its natural end (plHit >= 1 is a win in every end state) and the added ideas pass the unchanged canSave gates. They are the population the shadows already follow as 'a plan is already active' (Filtered 63 % against Saved 67 % on the trader's chart, n = 6: not distinguishable). TP3 % is understated for released runners.

**Risk.** A second same-direction idea on the same sweep now starts while the first is still open (Balanced already allows a second idea per sweep), so results cluster; open risk stays one plan because the release needs the stop at the entry (st.plBe; with Breakeven Off nothing changes). The runner's TP2 / TP3 lines vanish when the new plan is drawn. Strategy build: live-on-release takeovers enter one bar late. Compile risk low: one global bool, one local bool, one more call of an existing function; sameVp must be declared before L2498.

### slot-2 · Pending plans expire and re-arm in a loop: one setup fires 2-4 NEW IDEA alerts, counts as 2-4 ideas and starts a phantom shadow
- kind: defect · confidence: high · proxy delta: 89 · scope delta: 1 · verifier: unchecked

**Claim.** A pending plan whose TP1 prints before the fill expires, frees its gap and its cap slot, and the same gap is saved again one bar later with fresh targets: a new alert, nPlans + 1, nExp + 1 and a grey ○ tag every cycle. The last round removed both brakes (the plan is now armed on the gap's confirming candle, when TP1 is the still-running leg high, and expired pendings give the cap slot back). Shadows get one shot per zone, so Saved and Filtered are not measured alike.

**Evidence.** L1805-1807 `else if n > 0 and (d == 1 ? high >= array.get(L.tps, 0) : ...)` -> 'Expired · target first'. L2149-2150 `array.push(pool, st.legExt)` makes the leg extreme a target, and f_tpOk (L2160) tests only the distance from the entry, so a level between the entry and the current price is admitted too. L1916-1917 give the cap slot back, L1943-1944 `st.plFvg.used := false`; the same-bar rule (L2325) only delays the re-save by one bar; L2544 `st.nPlans += 1`, L2557 `newPlan := true`, L2913 alert; L1919 f_markIdea draws a tag for every state but 6. On the expiry bar the refused candidate ('same bar as the last result') starts a shadow on the plan's own gap, and L2516-2517 cancel it later without giving its count back. L2507 `dupShadow := usedFvg.barIdx == sh.lastFvgBar ...`: a shadow that expires the same way is never followed again. round6.diff: `beyond >= 0.25 * atrRisk` -> `beyond >= 0`, `bar_index > f.barIdx + 1` -> `bar_index > f.barIdx`, and the 'Expired' give-back.
Worked trace (1m long, wick 0, gap 25-32, CE 28.5, stop -2.5, R 31, far target 75; sim_rearm.py follows the file line by line): bar 3 high 47 -> saved, TP1 47, alert 1; bar 4 high 53 -> expired, shadow starts on the same gap; bar 5 -> saved, TP1 58, alert 2; bar 6 high 60 -> expired; bar 7 -> saved, TP1 60, alert 3; bar 12 fills. One setup: 3 alerts, nPlans 3, nExp 2, 2 grey tags, Filtered + 1. When TP1 lies under the price (a VP level the leg already crossed) the cycle repeats every two bars until the zone is 40 bars old: up to about 20 identical alerts.

**Proposed change.** (1) L2325 saveSlot, last parenthesis -> `(nz(st.plEndBar, -1) != bar_index or (st.plState == 4 and st.plDir != dirNow) or (st.plState == 5 and str.startswith(st.lastResult, "Expired")))`: an unfilled expiry leaves no position, so its zone re-arms on the same bar.
(2) f_planEnd L1912-1918: replace the three tests by `unfilled = state == 6 or (state == 5 and str.startswith(result, "Expired"))`; `if unfilled` -> `st.nPlans -= 1` and `st.ideaCount := math.max(0, st.ideaCount - 1)`; `if not unfilled` -> the existing f_markIdea(state) + win / loss / exp block. Rest of the function unchanged (state 5 still freezes the outline).
(3) Save branch, before L2518: `rearm = st.plState == 5 and nz(st.plEndBar, -1) == bar_index and st.plDir == d and st.plEntry == entry`; L2557 -> `newPlan := not rearm` (same idea with fresh targets: no second alert; nPlans nets to one because of (2)).
(4) f_shEnd L1845-1855: first line `unfilled = state == 5 and str.startswith(result, "Expired")`; before the final else insert `else if unfilled` -> `sh.nPlans -= 1`, `sh.lastFvgBar := -1`, `sh.lastBrkBar := -1`, `sh.lastOteBar := -1`; wrap the f_markTag call in `if not unfilled`; keep `sh.state := 0` as the last statement.
(5) L2516: add `and sh.hit == 0` to the condition and `sh.nPlans -= 1` to the body (a cancelled, undecided shadow had no outcome; a decided one keeps running).
README: 'ideas' = plans that filled plus the one waiting; a never-filled pending leaves no ○ tag; a zone whose shadow expired unfilled may be followed again; the same-bar exception.

**Effect on signals.** Real signals unchanged (a few more fills: a touch on an expiry bar is kept). Alerted and displayed signals fall to the true count: one alert per setup instead of 2-4 (up to about 20 when TP1 lies under the price).

**Effect on win rate.** None on Saved (unfilled pendings were never in the denominator). Filtered is then measured like Saved, so the gate comparison the trader relies on becomes fair.

**Risk.** 'Saved · N' and 'exp' drop to the true numbers, which reads as fewer signals than the current build would print. The alert is not repeated when only the targets moved: a trader working from the first alert keeps a nearer TP1 than the tracked one, so the stat is the stricter of the two. A zone can stay armed for zoneMaxAge + pendingBars bars, as today. No strategy-build effect (no position existed). Compile risk low; f_shEnd must still end with the plain `sh.state := 0`.

### slot-3 · The shadow slot stops in lean layouts and is held by shadows whose result is already decided: Filtered reads 0 on Mobile / Focus and undercounts everywhere
- kind: measure · confidence: high · proxy delta: 62 · scope delta: 1 · verifier: unchecked

**Claim.** shadowSlot requires useIdeaMk, so with the Mobile checklist, the Focus view or 'Mark past ideas' off no shadow ever starts, while the panel still prints 'Filtered · 0 · win –' and the ctrl column loses its shadow samples. In every layout one shadow runs at a time and keeps the slot through its own runner phase, and a saved VP-led plan spawns a clone shadow on its own cross.

**Evidence.** L2326 `shadowSlot = shadowMode != "Off" and useIdeaMk and sh.state == 0`; L289 `useIdeaMk = markIdeas and not isValue and not isLean`; L244-245 `isFocus = viewPreset == "Focus · Live idea" or isMobile`, `isLean = isMinLay or isMobile or isFocus`. The stats rows are written whenever the layout is not Minimal (L2869, L2892-2900), so Mobile and Focus show the Filtered row. Drawing is already guarded on its own: f_markTag L1768 `if useIdeaMk`. f_ctStart is called only from a shadow start (L2513) and a save (L2535).
Occupancy: a shadow runs the same lifecycle as a plan (f_lifeStep), so a filled shadow holds the slot about 44 bars in the slot-1 model plus up to 21 pending bars; 108 shadows on a 5,000-20,000 bar history kept the slot busy for a large part of it, and every refused A setup arriving meanwhile is neither counted nor followed. Winners hold the slot about 35 bars longer than losers, so setups that follow a shadow win are sampled less than those that follow a loss.
Clone: while a VP-led plan is active the hold count keeps running (L1245 fires 'VP Hold' again three closes after the save; L2501 resets the hold only when the slot was open), the candidate is refused as 'a plan is already active' and L2509 lets it start a shadow the first time: a later entry on the saved plan's own level, counted as a refused setup.

**Proposed change.** (1) L2326 -> `shadowSlot = shadowMode != "Off" and (sh.state == 0 or (sh.state == 2 and sh.hit >= 1))` (useIdeaMk dropped; nothing else reads shadowSlot).
(2) L2511-2512, between `why = st.pvBlock` and f_shStart(...): `if sh.state == 2` -> `f_shEnd(4, "TP" + str.tostring(sh.hit) + " ✓ · followed until the next shadow")`: books the win the shadow already is (hit >= 1 -> nWin in f_shEnd), draws its tag, leaves nFull alone. dupShadow already stops a shadow from being replaced by its own zone or cross.
(3) L2509 -> `dupShadow := sameVp or (...)`, sameVp as defined in slot-1 (declare it before L2505 if slot-1 is not built).
So: shadows run when marks are off and in every layout; tags stay off there.

**Effect on signals.** none

**Effect on win rate.** None (measurement). Filtered covers more of the refused setups and treats winners and losers alike; its TP3 % becomes a lower bound.

**Risk.** The ctrl value shifts in lean layouts (it gains the shadow placebo samples it has in the full layout). Slightly more work per bar in lean layouts. A decided shadow can be replaced before its last target, so Filtered TP3 % is understated. No drawing, alert or saved-idea change.

### slot-4 · An opposite-direction A setup must out-score a pending plan to replace it; a limit resting in the direction the market just left blocks the reversal
- kind: signals · confidence: medium · proxy delta: 4 · scope delta: 0 · verifier: unchecked

**Claim.** replaceOK asks for a strictly higher score and a better price measured in the candidate's own direction. For an opposite-direction candidate the price test is true in practice, so the score alone decides: a reversal that passes every gate with an equal or lower score is refused as 'weaker than the pending plan' until the pending plan's 21 bars run out. No separate expiry for a pending plan whose direction no longer matches dirNow is needed: replacement on a qualified opposite idea covers the throughput, and expiring earlier would only drop fills.

**Evidence.** L2484 `replaceOK = st.plState != 1 or (scoreNow > st.plScore and (d == 1 ? entry <= st.plEntry : entry >= st.plEntry))`; L2499 `not replaceOK ? "weaker than the pending plan"`. The pending plan is not re-armed once dirNow has flipped (the pick needs f.dir == d), so it lives at most 21 more bars (L1802).
Example: pending long at +28.5, score 6. Price runs to +70, sweeps London High at +72 and closes back: st.swDir = -1 and dirNow = -1 at once (external sweep, L2029-2030). Displacement down, CISD, leg 1.5 ATR, bear gap 58-64: the short candidate (entry 61 >= 28.5, score 6) fails `scoreNow > st.plScore`; the long stays armed below a market that has just turned, and the short is saved up to 20 bars late or not at all if its gap is retested meanwhile.

**Proposed change.** L2484 -> `replaceOK = st.plState != 1 or d != st.plDir or (scoreNow > st.plScore and (d == 1 ? entry <= st.plEntry : entry >= st.plEntry))`. The existing path L2518-2519 does the rest: f_planEnd(6, ...) -> nPlans - 1, ideaCount - 1, gap freed, f_planClear(), then the new plan with one NEW IDEA alert. Same-direction replacement is left as it is (it moves the limit to the deeper, discount entry the checklist asks for).

**Effect on signals.** Up slightly: the reversal idea is saved when it qualifies instead of late or never (a few per cent of pending plans).

**Effect on win rate.** None by bookkeeping: the replaced plan never filled, so no outcome is hidden.

**Risk.** Two opposite external sweeps within 20 bars can flip the pending plan back and forth, one alert per flip; each flip needs the full gate set, so it is rare. Compile risk nil (one more operand).

### slot-5 · Closing an active plan short of TP1 on a qualified opposite setup: buildable and honest, but not a default
- kind: both · confidence: medium · proxy delta: 105 · scope delta: 0 · verifier: unchecked

**Claim.** A fully qualified opposite setup is refused for the whole life of an active plan. Closing the plan at that close is realizable and can be counted without flattery, but it lowers the displayed win rate unless such plans would have reached TP1 less than about 0.7 times as often as the average plan, and its trigger is rare.

**Evidence.** Counting arithmetic (stop -1 R, TP1 +1 R, a live plan's position spread like the quasi-stationary density of a walk between the two): booked as a loss when the close is 0.25 R or more against the entry happens in 31 % of closes, the rest are scratches; without the rule the same plans win 50 %. With a share q of plans reversed the displayed rate is 0.5(1 - q) / (1 - 0.691 q): 48.3 % at q = 10 %, 46.4 % at 20 %. Break-even needs those plans to reach TP1 in under 0.69 x the base rate (35 % at a 50 % base, 44 % at 63 %).
Rarity: an internal sweep cannot overturn an external, reaction-confirmed idea (L1347 keepExt); dirNow follows the plan's own sweep while it lives (L2028-2030, thesisWindow 120 > planMaxBars 90); an untaken external level 0.5 R or more beyond the entry is in the plan's target pool (L2137-2142), so most opposite external sweeps print TP1 first and fall under slot-1.

**Proposed change.** Not for the default build. If built: next to `runner` add `rev = revClose and st.plState == 2 and st.plHit == 0 and dirNow == -st.plDir`; saveSlot and the Slot tick use `(st.plState != 2 or runner or rev)`; the `if st.plState == 2` block of slot-1 becomes `xR = (close - st.plEntry) * st.plDir / st.plR` and `f_planEnd(st.plHit >= 1 or xR <= -0.25 ? 4 : 5, st.plHit >= 1 ? "TP" + str.tostring(st.plHit) + " ✓ · runner closed for the next idea" : "Reversed · closed at " + str.tostring(xR, "#.##") + " R by an opposite setup")`. Counting: 0.25 R or more against the entry = state 4 = nLoss, tag ✗; anything better = state 5 = nExp, tag ○; never a win, because TP1 was not reached. The strategy build flattens at the same close because plState leaves 2. revClose = false, or a Custom-only input (about +100 proxy with its tooltip). Evidence first, at no cost: hover the shadow tags that read 'a plan is already active' on the opposite side and compare the fate of the plan they met with the Saved rate.

**Effect on signals.** Up slightly (the reverse idea is saved instead of shadowed); rare under the current sweep rules.

**Effect on win rate.** Down about 1.7 points per 10 % of plans reversed if the opposite setup carries no information; up only if those plans reach TP1 less than about 0.7 x the base rate.

**Risk.** Books early exits of plans that would have won as scratches and adverse exits as losses; state 5 frees the plan's gap (L1943), as a stale timeout does today. Without a switch it cannot be turned off. Compile risk low.

### slot-6 · Cooldown: the VP-cross term still cools the re-based sweep that the last round meant to free
- kind: signals · confidence: medium · proxy delta: 7 · scope delta: 0 · verifier: unchecked

**Claim.** After a stop-out through the sweep wick the sweep term of the cooldown is cleared, but coolVpBar is always set, so a same-direction VP cross that is still alive keeps `cooled` true and the second-sweep re-entry reads 'NO · cooldown after a stop-out'. For VP-led plans the VP term can never bite (the context is reset when the plan ends), so it only ever hits price-action plans.

**Evidence.** L1924-1926 `st.coolDir := st.plDir`, `st.coolSwBar := nz(st.rebaseBar, -1) == bar_index ? -1 : st.swBar`, `st.coolVpBar := st.vpBar`; L2322 `cooled = coolStop and dirNow == nz(st.coolDir) and ((st.swDir == dirNow and st.swBar == nz(st.coolSwBar, -1)) or (st.vpDir == dirNow and st.vpBar == nz(st.coolVpBar, -1)))`; L1938-1939 a VP-led plan calls f_vpReset() at its end (vpDir 0; a later cross has a new vpBar). README, Starvation round item 6: 'that re-based sweep is neither cooled nor spent'.
Example: PD VAL crossed up 25 bars ago (st.vpDir = 1, vpBar = b0). A long from a London-low sweep sitting above that level is stopped under the wick: the sweep is re-based on that bar and coolSwBar = -1, but coolVpBar = b0. Price never closed 1 ATR back under PD VAL, so the VP context lives on (vpWindow 60) and every long candidate of the new sweep is cooled for up to 35 more bars.

**Proposed change.** L1926 -> `st.coolVpBar := st.swDir == st.plDir ? -1 : st.vpBar`: a plan that had a sweep of its own direction is cooled on that sweep only; a plan built on VP context alone stays cooled on its cross.

**Effect on signals.** Up slightly: second-sweep re-entries after a stop through the wick while a same-direction VP cross is alive (perhaps 10-20 % of such stop-outs).

**Effect on win rate.** Unknown; these are the re-entries the last round already intended to allow, with a fresh displacement, shift and zone required.

**Risk.** A failed price-action idea can be followed sooner by a same-direction idea on the re-based sweep. Compile risk nil.

**Auditor notes.** Nothing here was compiled or run in Pine; the figures come from tracing the file and from two paper models.

DEFAULT SET FOR BALANCED: slot-1, slot-2, slot-3, slot-4, slot-6. Built together on a private copy they measure proxy 47,792 (+273) and 524 scopes (+3); the use-before-definition scan is clean. slot-5 is a design only and should not ship by default.

WHY THE WIN RATE CANNOT FALL THROUGH THESE RULES (and what can still move it):
- slot-1 ends a plan only after TP1, and f_planEnd books plHit >= 1 as a win in every end state, so no loss is relabelled and no win is invented. The extra ideas pass the unchanged gate set. Their own hit rate is the open question: they are the 'a plan is already active' shadows the Filtered row already measures.
- slot-2 and slot-4 touch only pending plans that never filled, which were never in the win-rate denominator.
- slot-3 is measurement only. slot-6 un-cools re-entries the last round already meant to allow.
- TP3 % falls for released runners (understated, not flattered).

HOW LONG THE SLOT IS BLOCKED TODAY (bars; 1m / 5m clock):
- Pending: 21 bars per arming (21 min / 1 h 45), up to about 61 bars per zone through re-arming (zoneMaxAge 40 + 21). A pending plan lets in only a higher-scoring, deeper same-direction setup or a higher-scoring opposite one.
- Active without TP1: at most 91 bars (1 h 31 / 7 h 35); model mean 27, p90 55.
- After TP1: no limit; model mean 35, p90 73, p99 138 (35 min, 1 h 13, 2 h 18 / 2 h 55, 6 h 05, 11 h 30). Plans are not ended at a session close, the daily break or the weekend.
- Same bar as the last result: 1 bar. Quiet periods: 5 min after a session open, 15 bars after a two-sided sweep (15 min / 75 min), 15:45-16:00. Cooldown: until the sweep re-bases or the VP cross changes, up to 120 bars.
- NY AM on 1m is 150 bars: one winning plan takes about 8 + 27 + 35 = 70 of them. On 5m the average filled plan (44 bars = 3 h 40) outlasts NY AM.

QUESTION (c), pending plan whose direction no longer matches dirNow: no expiry rule. It is not re-armed after the flip, lives at most 21 more bars, and slot-4 lets the qualified opposite idea replace it at once. Expiring it earlier would only remove fills whose quality is unmeasured.

QUESTION (a) variants: the recommended version closes the runner at the hand-over bar, so panel, stats and strategy build agree. The option that keeps following TP2 / TP3 in a fourth Life is in slot-1's change text.

FOR THE NEIGHBOUR LENSES (one line each):
- lifecycle: a target that lies between the entry and the current price is admitted for a pending plan (f_tpOk checks the distance from the entry only), which is why 'target first' fires trivially; and 'Stale · timed out' is booked as exp whatever the open loss.
- funnel: a two-sided sweep of internal pivots sets swDir 2, wipes a live external idea and blanks every candidate for up to 30 bars plus the 15-bar quiet period.
- decision: nothing alerts when a pending plan fills or when a runner is closed for a new idea.
- evidence: the Filtered row has no split between slot refusals and gate refusals.
- diet: the three identical Life.new(...) constructors fold into one helper (about -124 proxy, +1 scope).

SCRATCH FILES (private copies and models, repository untouched):
- /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/slot/all.pine (default set combined)
- /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/slot/s1.pine, s1b.pine (runner followed to TP3), s2f.pine, s3.pine, s4.pine, s5.pine (reversal design on top of all), s6.pine (one proposal each)
- /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/slot/sim_slot.py (slot occupancy model)
- /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/slot/sim_rearm.py (expire / re-arm trace, current build against the fix)

---

## Lens: scoring (5 findings, not verified)

### scoring-1 · The Time point cannot be earned by the IFVG models: the score tests the bar the original gap formed on, not the inversion bar
- kind: defect · confidence: high · proxy delta: -20 · scope delta: 0 · verifier: unchecked

**Claim.** The Time point requires the entry zone's formation bar to be at or after the sweep bar. An IFVG is an opposing gap left on the way INTO the sweep, so the first inversion after a sweep (the checklist's model 1) fails that test in every session and scores one point less than an FVG Retest on the same tape. Mapped 3m / 5m entry gaps anchored just before the sweep bar fail it too.

**Evidence.** L2223: `zoneWin = not na(zoneF) ? ((zoneF.inKz or zoneF.inSb) and zoneF.barIdx >= st.swBar) : swOK and st.mssOK ? st.mssInWin : (inKzAm or inKzPm or inSbAm or inSbPm)`. The flags are stamped once, at formation (L1593 `Fvg.new(..., inKzAm or inKzPm, inSbAm or inSbPm, close, close)`); an inversion only changes invBar / state / used (L1613-1617). f_pickIfvg asks for `f.invBar >= sinceBar` (L2058), i.e. the INVERSION after the sweep, never the formation. IFVG Retest and IFVG Close are chosen before FVG Retest (L2357-2365), so when both zones exist the candidate is scored on the IFVG. L2352 comment: a mapped gap's anchor 'may precede the sweep candle by up to one HTF bar' (the picker allows it, the score does not). Worked example, 1m: 09:43 a bearish gap 21,470-21,480 forms (barIdx = 09:42, inKz true); 09:46 the London low 21,440 is swept to 21,432 (st.swBar = 09:46); 09:49 closes 21,486, the gap inverts (invBar = 09:49), model IFVG Close pending at 21,475. zoneWin = true and (09:42 >= 09:46) = false: Time not ticked although gap, sweep and inversion all sit inside 09:30-11:00. A displacement FVG formed at 09:48 on the same tape gets the point. Only an opposing gap formed after the sweep bar (a later pullback gap) can earn it.

**Proposed change.** 1) After L697 add a global: `inWin = inKzAm or inKzPm or inSbAm or inSbPm`. 2) type Fvg (L499-500): delete the field `bool inSb`; `inKz` now means formed, or for an IFVG inverted, inside a window. 3) L1593: replace `inKzAm or inKzPm, inSbAm or inSbPm, close, close))` with `inWin, close, close))` (positional constructor: 18 arguments for 18 fields). 4) f_fvgUpdate, inside `if owned`, after L1617 `f.used := false`: add `f.inKz := inWin` (the IFVG forms on its inversion candle, as the checklist says). 5) L1438: `st.mssInWin := inWin`. 6) L2223: `zoneWin = not na(zoneF) ? zoneF.inKz : swOK and st.mssOK ? st.mssInWin : inWin`. The dropped `barIdx >= st.swBar` test is redundant: f_pickFvgRetest already requires `f.barIdx >= sinceBar` and f_pickIfvg `f.invBar >= sinceBar`. No input or preset value moves.

**Effect on signals.** Up, New York killzones only (London too once scoring-2 is in). IFVG candidates inverted inside a window gain one point: on the paper model (see notes) their A rate goes from about 60 % to about 86 %, A+ from about 9 % to about 29 % (the 'A+ may add one' slot and the replace-pending rule). If a third of killzone candidates are IFVG models that is roughly +10 % A setups in the killzones, about +0.5 per day on 1m; fewer saved ideas than that because the save slot binds in New York.

**Effect on win rate.** None expected by construction: the promoted ideas pass exactly the bar that FVG Retest ideas pass today. The only evidence (Filtered 108, 63 %) pools both models, so the IFVG model's own rate is unmeasured.

**Risk.** More A grades in New York for one family: parity with FVG Retest, not a looser rule, but it is a change inside 09:30-16:00. Compile: the positional Fvg.new argument count must match the field list after removing inSb (checked on a copy: 18 / 18); inWin must sit above f_fvgAdd (L1576) and f_fvgUpdate (L1607), which a line after L697 does.

### scoring-2 · London has no killzone: the same setup is A at 09:50 and B at 03:10
- kind: signals · confidence: medium · proxy delta: 59 · scope delta: 0 · verifier: unchecked

**Claim.** The Time point exists only for zones formed 09:30-11:00 and 13:30-15:30 New York (the Silver Bullet windows 10-11 and 14-15 are subsets, so that flag never adds anything). Inside those windows A needs 2 real confluences out of 8; at every other hour it needs 3 of the same 8, and A+ 4 instead of 3.

**Evidence.** L221-222 `kzAm "0930-1100"`, `kzPm "1330-1530"`; L227-228 `sbAm "1000-1100"`, `sbPm "1400-1500"`; L694-697; L2223 (Time). Balanced deducts two gate points for a price-action idea with an external sweep (f_freePts L2234-2239 with qualityFloor L262 and needMss L259), so A = 3 of the other nine. Textbook London reversal, 1m, Asia low 21,400.00: 03:10 O 21,404 H 21,405 L 21,394.50 C 21,402.25 (sweep); 03:11 H 21,409 C 21,408; 03:12 O 21,408 H 21,421 L 21,404.50 C 21,420 (displacement, CISD); 03:13 L 21,416 H 21,424: FVG 21,409-21,416, entry 21,412.50, ATR(14) about 6.5, leg 29.5 = 4.5 ATR, stop 21,392.88, R 19.6. Score at 03:13: External yes (gate), Shift yes (gate), Leg >= 3 ATR yes, Discount no (the entry is 61 % up the leg, the test needs <= 21,409.25), SMT no (the 03:10 pivot confirms at 03:15), Time no, Unicorn no, Value structure no; open: HTF FVG / daily bias, VP cross, VWAP side (overnight that VWAP is yesterday's cash anchor). It is A only if two of those three hold (about 40 % at rates .4 / .5 / .4); at 09:50 the identical tape needs one (about 82 %). Paper model over all nine points: A 60 % without Time, 86 % with it (35 / 68 % pessimistic, 77 / 94 % optimistic); A+ 9 % vs 29 %.

**Proposed change.** 1) After L222 add `kzLdn = input.session("0200-0500", "Killzones · London", inline = "kz0", group = GS)` and reword the kzPm tooltip (107 characters): "Killzones (NY time): the 'Killzones' window saves ideas only in these; a zone formed in one = 'Time' point." 2) After L697: `inKzLdn = f_inSess(kzLdn)` and extend the global of scoring-1 to `inWin = inKzAm or inKzPm or inSbAm or inSbPm or inKzLdn`. 3) L738: `if confirmed and ((inKzAm and not inKzAm[1]) or (inKzPm and not inKzPm[1]) or (inKzLdn and not inKzLdn[1]))` (one more bucket for the one-idea-per-killzone cap). 4) L2321: `(tradeWindow == "Killzones" and (inKzAm or inKzPm or inLate))` -> `(tradeWindow == "Killzones" and (inWin or inLate))`. No preset value moves: Balanced stays 'Any', only its Time point changes; Strict's Killzones window gains 02:00-05:00. Asia stays without the point on purpose (range-building session, 1m risk of a few points).

**Effect on signals.** Up in London only. 02:00-05:00: A rate of complete external-sweep candidates from about 60 % to about 86 % (x1.2 to x2 across the parameter sets), A+ about x3. Assuming about 2 complete candidates per London morning on 1m: A setups 1.2 -> 1.7 per morning, saved ideas roughly +0.3 to +0.5 per morning (cap of 2 per session); about a third of that on 5m. New York 09:30-16:00: unchanged. Asia, 05:00-09:30, 16:00-02:00: unchanged.

**Effect on win rate.** Unknown, no London-only measurement exists. The promoted ideas carry 2 real confluences, the standard New York killzone ideas already meet (the population behind 63-67 %). The Time point carries no directional information in any session.

**Risk.** London follow-through may be weaker than New York's: the Saved and Filtered rows after the change are the test; if 02:00-03:00 proves weak the input can be set to 0300-0500. On IG a London risk of 8-20 points against a 1-2 point spread costs 5-25 % of R that the stats do not see. More London A ideas fill the 02:00-09:30 cap bucket earlier (slot lens). Compile: none beyond a new input and a bool.

### scoring-3 · The SMT of the sweep is recorded 5 bars after it (25 minutes on a 5m chart), after the plan is armed
- kind: both · confidence: medium · proxy delta: 87 · scope delta: 2 · verifier: unchecked

**Claim.** An SMT is only written when the swing confirms as a pivot, smtPiv = 5 bars later, while the plan is armed 2-4 bars after the raid and its score is frozen at save. At arming the SMT point can therefore only come from an older divergence (valid 120 bars: 2 hours on 1m, 10 hours on 5m), never from the divergence at the sweep, which is what checklist step 3 asks about.

**Evidence.** L1495 `smtPl = ta.pivotlow(low, smtPiv, smtPiv)`; L1537-1547 `if not na(smtPl) ... if not na(prevPl) and smtPl < prevPl ... st.smtDir := 1 / st.smtBar := bar_index`; L131-132 smtPiv 5, smtValid 120; L1555 `smtFresh = st.smtDir != 0 and bar_index - st.smtBar <= smtValid`; L2221 the point. Plans arm 'from the gap's confirming candle on' (L2039-2044), the score is stored once (L2541 `st.plScore := scoreNow`). London example of scoring-2: raid low 21,394.50 at 03:10 is below the last confirmed pivot low (say 21,406 at 02:50) while ES holds 4,713.00 against 4,712.25: a bullish SMT exists on the closed 03:10 bar, the plan is armed at 03:13, the SMT is recorded at 03:15; on 5m at 03:35. A candidate that is B without it is refused and the first retest (README Starvation 3: 'the immediate retest, the common 1m case') passes before the point arrives.

**Proposed change.** Insert at global scope directly above L1555 (`smtFresh = ...`), after the confirmed-pivot block: `if confirmed and sweepEvent and (st.swDir == 1 or st.swDir == -1) and cmpT1 == time and cmpT1[smtWin - 1] == time[smtWin - 1]` / (indented) `if st.swDir == 1 ? st.swExt < prevPl and cmpLo1 > prevPlC1 : st.swExt > prevPh and cmpHi1 < prevPhC1` / (indented twice) `st.smtBar := math.max(st.smtDir == st.swDir ? nz(st.smtBar, 0) : 0, bar_index - smtValid + 2 * smtPiv)`, `st.smtDir := st.swDir`, `st.smtWho := f_symShort(smtSym1)`. Meaning: on the bar that registers a sweep, the raid extreme is beyond the chart's last confirmed swing while comparison 1's extreme of the last 11 bars is not beyond its own. The record is provisional: it counts for 2 x smtPiv bars; the confirmed pivot then renews it for the full validity and fires the existing alert and connector. Do NOT set smtEvent (no alert text or title changes, no double alert). Comparison 2 keeps the confirmed path only. No input or preset value moves.

**Effect on signals.** Small, every session, both timeframes. The SMT rate at arming goes from about 12 % (older divergences) to about 28 %: A at arming 56 -> 61 % outside a window, 84 -> 87 % inside; A+ 25 -> 30 % inside. Largest relative effect on 5m, where the point is otherwise unavailable for the first 25 minutes of every idea.

**Effect on win rate.** Neutral to slightly positive: the point then describes this raid instead of an older swing, and the ideas it promotes are filled on the first retest rather than armed after it. Unmeasured.

**Risk.** A divergence the comparison erases one or two bars later counts for up to 10 bars (then expires; the confirmed logic does not renew it). On an account without real-time CME data `cmpT1 == time` is false live, so the provisional record exists on history only, the same gap the confirmed SMT already has (see notes). Compile: a ternary as an if condition and int arithmetic on st.smtBar; prevPl / prevPh (L1496-1503), cmpLo1 / cmpHi1 (L406-407) and sweepEvent (L1313) are all declared above.

### scoring-4 · A sweep that raids a mapped VP boundary earns no VP point unless price had closed beyond it first
- kind: signals · confidence: low · proxy delta: 41 · scope delta: 0 · verifier: unchecked

**Claim.** VP context is only created by a close-to-close cross of a level. The field guide's own example of a grade improving ('London High is taken near a mapped VP boundary', 'If VP and G2S align in direction/timing, the grade can improve') is a wick through the level with the close back inside, which registers nothing, so the VP point stays empty for the documents' showcase setup.

**Evidence.** L1203-1204 `up = close > L and close[1] <= math.min(L, Lp)`, `dn = close < L and close[1] >= math.max(L, Lp)`; L2222 `f_addPt(p5, t5, led == "VP-led" or st.vpDir == d, "VP aligned")`. Example: Asia low 21,400.00, PD VAL 21,398.00; the 03:10 candle trades 21,394.50 and closes 21,402.25: liquidity and value boundary are both raided and reclaimed, yet every close stayed above 21,398, no cross is recorded, st.vpDir keeps the direction of the last cross on the way down and the hover reads VP aligned not ticked. Field guide sections 04 and 13 (ug.txt) for the quotes.

**Proposed change.** Generalise the existing helper instead of adding one (no new scope). L2078-2086: rename `f_stackedVp(float entry)` to `f_vpNear(float p, float tol)`, replace `math.abs(L - entry) <= atr * 0.5` by `math.abs(L - p) <= tol`, and return `cnt` instead of `cnt >= 2`. Call sites: L2203 `conf += f_vpNear(entry, atr * 0.5) >= 2 ? 1 : 0`; L2227 `(not na(entry) and f_vpNear(entry, atr * 0.5) >= 2)`; L2222 `led == "VP-led" or st.vpDir == d or (swOK and f_vpNear((st.swExt + st.swLevel) / 2, math.abs(st.swExt - st.swLevel) / 2 + 0.25 * atr) >= 1)`: a shown, eligible VP level lies inside the raid (swept level to wick, plus 0.25 ATR). f_freePts, the quality floor and f_grade's vpAligned stay as they are (they read st.vpDir). No input or preset value moves.

**Effect on signals.** Small, every session. With 12 levels over roughly 300 points and a raid band of 5-12 points in New York (3-6 overnight), VP aligned goes from about 50 % to about 58 % of sweep candidates: A +1.5 to +3 points of percentage (60 -> 63 % outside a window, 86 -> 88 % inside).

**Effect on win rate.** Neutral: a location confluence the method's documents use as their example; unmeasured.

**Risk.** A deep raid covers a wide band, so the point is easier for 15+ point sweeps; the 0.25 ATR tolerance is a judgment. The VP Context row can read 'Opposite direction' while the hover ticks VP aligned. Compile: the three call sites must all be renamed (the function sits above f_grade and f_score).

### scoring-5 · 'Any hour' includes the 17:00-18:00 maintenance hour, where every threshold shrinks with the tape
- kind: winrate · confidence: low · proxy delta: 18 · scope delta: 0 · verifier: unchecked

**Claim.** Under Balanced the only quiet periods are the first 5 minutes of a session, 15 bars after a two-sided sweep and 15:45-16:00. Nothing covers the daily futures halt, and because every gate is ATR-relative, a tape with a 1-2 point ATR on the 24h IG CFD still produces complete setups, with a risk smaller than the spread.

**Evidence.** L255 `tradeWindow = isStrict ? "Killzones" : isBal ? "Any" ...`; L2320 `quietNow = (openQuietMin > 0 and ... time - sesOpenTime < openQuietMin * 60000) or (reviewQuiet > 0 and ...) or (mocQuiet and inMoc)` with L699 `inMoc = f_inSess("1545-1600")`. ATR-relative gates: L1571 `minGap = math.max(minFvgPts, minFvgAtr * atr)` (0.25 ATR), leg 1.5 ATR (L257), stop floor 0.5 ATR (L2431). With ATR 2: gap >= 0.5 point, leg >= 3 points, stop >= 1 point, so R of 1-3 points against an out-of-hours IG spread of 2 or more.

**Proposed change.** After L699 add `inHalt = f_inSess("1655-1805")`; in L2320 replace `or (mocQuiet and inMoc)` with `or (mocQuiet and (inMoc or inHalt))`. mocQuiet is already true in both presets and false in Original, so no input is added and the refusal reads 'quiet period (open / review / close)'.

**Effect on signals.** Down slightly, on purpose. NQ futures: only the last 5 minutes before the halt and the first 5 after the 18:00 reopen. IG CFD: whatever the engine saved inside the hour (a guess: 0 to 1 per day on 1m).

**Effect on win rate.** Realised: up on IG (those fills are not available at the plotted price). Displayed: direction unknown, the removed ideas are few.

**Risk.** If the IG feed prints no bars between 17:00 and 18:00 New York the change is a no-op: check the chart first. A plan armed before 16:55 can still fill inside the hour. A general minimum-risk-in-points gate (fill-model lens) would make this redundant.

**Auditor notes.** Nothing here was compiled. Each change was applied to a private copy and passed the three local helpers only (scopes, size proxy, definition-order scanner: same nine false positives as the base). All five together: proxy 47,519 -> 47,704 (+185), scopes 521 -> 523. Test build: /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/scoring/t_all5.pine; patch scripts (exact string replacements on base.pine) in the same folder: patch_time.py (arguments: base out ifvg,ldn), patch_smt2.py, patch_vp.py, patch_halt.py; paper model: pb.py, pb2.py. scoring-2's +59 assumes scoring-1 is in (+67 alone).

Every percentage is a paper model, not a measurement: independent point rates of leg .35, HTF / daily .40, SMT .25, VP .50, Discount .70, Unicorn .15, Value .10, VWAP .40 for a price-action idea with an external sweep. Candidate counts per session are assumptions.

Where each of the 11 points can be earned overnight. External sweep, Shift, Leg >= 3 ATR, Discount, Unicorn: any hour (ATR-relative or structural). HTF FVG / daily bias: any hour, but overnight-born 15m gaps rarely reach the fixed 10-point floor (L1671), so it leans on New York-born gaps and dayBias. SMT: whenever ES trades, five bars late. VP aligned: any hour except 12:00-13:29; twelve levels overnight (DEV = profile from 16:00, eligible after 20 bars; OV = the 13:30-16:00 profile; PD = previous overnight; PW). Time: never. Value structure: tolerance 0.5 x chart ATR, about 5 points in New York and 2 overnight on 1m; the 80 % rule is armed overnight only if the 16:00 bar closed outside the afternoon value area. Day type / VWAP: the trend half exists only from 10:40 (11:20 on 5m: the vote needs 10 bars after the IB, L734) to 16:00; the VWAP half exists at every hour, because ta.vwap anchored at 09:30 (L703) keeps accumulating, so overnight it is yesterday's cash VWAP. So overnight 10 points are reachable in principle and the working pool is 8, against 9 in a killzone.

Point 11 orientation (the question asked): it is a trend-side point. A session-low reversal earns it only when the sweep is a stop-run above the VWAP, and a DEV-profile rotation from VAL / VAH cannot earn it (the POC, near the VWAP, lies ahead by construction). I do not recommend flipping it for reversal families: a session-low sweep is below the session VWAP by construction, so the flipped point is implied, and with Time and the mostly implied Discount an A becomes automatic inside a window (A 86 -> 91 % inside, 60 -> 70 % outside); it also rewards fading before the trend-day lock can engage. An overnight anchor would make the overnight test one that a session-low sweep fails (A outside windows 60 -> 52 %). Previous-day premium / discount ((pdHigh + pdLow) / 2 is already available) as a twelfth point adds 13 points of percentage outside windows and 6 inside, and rewards fading gap days. Leave point 11 this round and settle the orientation with a present / absent by win / loss counter on the shadow lifecycle (evidence lens).

Inside a window A already means 2 real confluences out of 8, about 86 % of complete external-sweep candidates on paper, consistent with 114 A setups in the trader's history. The grade is a weak filter there; the gates select. If the round wants the grade to select, raise 'A at' rather than add points.

Considered and not proposed. A pre-market window 08:30-09:30 for Time (+53 proxy by the same pattern): ideas armed there run into the 09:30 open with stops sized on pre-market ATR. Macro windows as Time: a 20-minutes-per-hour lottery that also ticks at lunch. OTE Retest gets Discount by construction (entry 70.5 % retrace, test 50 %): A 70 / 93 % today against 37 / 70 % without the implied point, so the README's '3 independent confluences' does not hold for OTE; fixing it only removes signals. The scoreAp tooltip and the L2213 comment say 10 points; there are 11.

Neighbour topics, one line each. Fill model: overnight 1m risk is 4-8 points against a 1-2 point IG spread. Slot: more London A ideas fill the 02:00-09:30 bucket before the 08:30 releases. Funnel: the 10-point floor also gates mapped 3m / 5m entry gaps on a 1m chart, while a 5m chart accepts the same gap at about 6 points. Funnel: the Balanced value bias reads the narrow 13:30-16:00 profile all night, so non-external ideas are refused more often overnight than in the morning.

Feed checks for the IG chart. If the Day row reads 'VWAP 0 %' the feed has no volume: point 11 and the trend-day vote are dead there. If the SMT row never ticks live but does after a reload, ES1! is delayed on the account: use a same-vendor S&P 500 symbol as Comparison 1.

---

## Lens: evidence (7 findings, not verified)

### evidence-1 · Part 1: evidence tally, stats rows that show wins / decided against the win % they need, hover attribution (model, session, grade, refusing gate)
- kind: measure · confidence: high · proxy delta: 767 · scope delta: -1 · verifier: unchecked

**Claim.** The two stats rows print one percentage each with its sample hidden (the count shown is ideas started, the % is over decided ones), no attribution (which gate refused the 108, which model or session wins) and no baseline. With TP1 allowed at 0.5 R and a fill that needs a close beyond the zone, a tape with no edge at all already reads 62-80 % wins, so 'Saved 67 % vs Filtered 63 %' cannot be read by the trader or by this round.

**Evidence.** L2849-2850: `shadowTxt = "Filtered · " + str.tostring(sh.nPlans) + " · win " + (shDecided > 0 ? str.tostring(math.round(100.0 * sh.nWin / shDecided)) + "%" ...`: nPlans is printed, the decided count is not. Outcomes fall into one counter per row (L1848-1853 `if sh.hit >= 1 / sh.nWin += 1 / else if state == 4 / sh.nLoss += 1 / else / sh.nExp += 1`, L1920-1929 the same on st.*). The refusing gate survives only as text for one tag hover (L1879 `sh.why := why`, L2511 `why = st.pvBlock`), and L2499 names the slot first (`not saveSlot ? (st.plState == 2 ? "a plan is already active" ...`), so a refusal while a plan is live never records the gate it also failed.
Baseline: L189 `minTp1R = input.float(0.5, ...)`; L1792 `held = ... close > math.max(L.entry + confirmDistAtr * atrRisk, nz(L.zTop, L.entry))` (L211 0.1, L325 atrRisk = 5m ATR on a 1m chart). Worked NQ long (README example): wick 0, gap +25/+32, entry 28.5, stop -2.5 (R 31), TP1 +59.5 (shown as 1.0 R). The fill needs a close above max(28.5 + 0.1 x 25, 32) = 32; at a fill close of +36 the trader risks 38.5 to make 23.5, so breaking even at TP1 needs 38.5 / 62 = 62 % wins. TP1 at the 0.5 R minimum (+44) needs 38.5 / 46.5 = 83 %. A tight 1m case (gap +9/+13, CE 11, stop -2.5, TP1 +24.5, fill close 16.5) needs 19 / 27 = 70 %. Monte Carlo of f_lifeStep's own rules on a driftless tape (mc_needs.py, 60,000 ideas per case; mc_needs5.py for 5m): win 61.9 % / needs 61.4 %; 80.2 / 81.2; 69.6 / 70.9; 5m 62.3 / 62.6. 'needs' tracks a no-edge tape within about 1 point, and the trader's 67 % and 63 % sit inside that band.
Sample: 4/6 has a 90 % interval of 35-88 %; P(4/6 or better | true rate 63 %) = 61 %; telling 63 % from 58 % takes about 430 decided ideas, 68 % from 58 % about 105 (mc_adaptive.py).

**Proposed change.** Built and measured as final_p1.pine (patch_final.py, piece p1). Line numbers are the current file's.
(1) type Life, after `bool   ceHit` (L678) add:
    int    ses          // evidence buckets of the idea: session at arming · the one gate it failed (na = none)
    int    gate
    float  ac           // the fill a trader following the panel gets: close of the bar the idea went active (the entry itself when a touch fills)
Delete `int nWin` and `int nLoss` from State (L581-582) and Life (L668-669) and `nWin = 0, nLoss = 0, ` from the four constructors (L912-915).
(2) After L693 (inSesArr) add:
sesIx = 8 + (array.indexof(inSesArr, true) + 6) % 6      // 8 Asia · 9 London · 10 NY AM · 11 NY PM · 12 midday (Full NY only) · 13 other hours
(3) f_lifeStep, after `L.bar := bar_index` (L1818) add: `L.ac := confirmFill ? close : L.entry`
(4) Above f_shEnd (L1845) add:
var array<float> ev = array.new<float>(174, 0.0)
var array<string> evN = array.from("win", "IFVG Retest", "IFVG Close", "FVG Retest", "Breaker Retest", "OTE Retest", "VP Retest", "VP Hold", "@ Asia", "@ London", "@ NY AM", "@ NY PM", "@ midday", "@ other", "A+", "A", "B", "✗ plan live", "✗ quiet", "✗ cooldown", "✗ HTF bias", "✗ quality floor", "✗ grade", "✗ HTF / SMT", "✗ late", "✗ trend day", "✗ session cap", "✗ 2+ gates")
var int evT0 = time
f_evIdea(Life L, int pop, int state) =>
    dec = L.hit >= 1 or state == 4 ? 1.0 : 0.0
    need = math.min(1, (L.dir * (L.ac - L.entry) + L.R) / (math.abs(array.get(L.tps, 0) - L.entry) + L.R))
    for b in array.from(0, array.indexof(evN, L.model), L.ses, array.indexof(evN, L.grade), L.gate)
        i = ((nz(b, 28) + 29) % 29 * 2 + pop) * 3
        array.set(ev, i, array.get(ev, i) + dec)
        array.set(ev, i + 1, array.get(ev, i + 1) + math.min(L.hit, 1))
        array.set(ev, i + 2, array.get(ev, i + 2) + dec * nz(need, 0.5))
(buckets: 0 all · 1-7 model · 8-13 session · 14-16 grade · 17-27 gate · 28 unused; per bucket and population 0 saved / 1 filtered: decided, TP1 wins, sum of needs; needs = (fill - stop) / (TP1 - stop).) Replace L1846-1853 of f_shEnd by:
    sh.nFull += state == 3 ? 1 : 0
    sh.nExp += sh.hit >= 1 or state == 4 ? 0 : 1
    f_evIdea(sh, 1, state)
(5) f_shStart, after `sh.why := why` (L1879) add `sh.ses := sesIx` and `sh.ac := close`.
(6) f_planEnd: replace L1920-1923 (`if st.plHit >= 1` / `st.nWin += 1` / `else if state == 4` / `st.nLoss += 1`) by
        f_evIdea(pl, 0, state)
        st.nExp += st.plHit >= 1 or state == 4 ? 0 : 1
        if st.plHit < 1 and state == 4
(the four cooldown lines L1924-1927 stay under that if) and delete L1928-1929 (`else` / `st.nExp += 1`).
(7) Candidate block, right after the f_shStart call (L2512), same indentation:
                gOK = array.from(biasOK, floorOK, gradeOK, optOK, lateOK, trendOK, capOK)
                gNo = array.indexof(gOK, false)
                sh.gate := gNo < 0 ? (not windowOK ? 18 : cooled ? 19 : 17) : gNo != array.lastindexof(gOK, false) ? 27 : 20 + gNo
Rule: an idea goes to the ONE gate it failed, whatever the slot did (a first-failing bucket would credit gate A with ideas gate B refuses anyway; an every-failing bucket overstates what opening one gate releases); two or more failed gates go to '2+ gates'; no failed gate means the window (18), the cooldown (19) or the plan slot (17) refused it.
(8) Save branch, after `st.plLegExt := st.legExt` (L2534):
            pl.model := model
            pl.grade := gradeNow
            pl.ses := sesIx
            pl.ac := close
(9) After f_add (L2820):
f_evLine(int b, int pop) =>
    i = (b * 2 + pop) * 3
    n = array.get(ev, i)
    w = array.get(ev, i + 1)
    e = array.get(ev, i + 2)
    z = (w - e) / math.sqrt(math.max(e * (1 - e / n), 0.1))
    array.get(evN, b) + " " + (n > 0 ? str.tostring(w) + "/" + str.tostring(n) + " = " + str.tostring(math.round(100 * w / n)) + "% (needs " + str.tostring(math.round(100 * e / n)) + "%)" + (z > 2 ? " ▲" : z < -2 ? " ▼" : "") : "–")
f_evTip(int pop) =>
    s = "Since " + str.format_time(evT0, "d MMM HH:mm", TZ) + " · TP1 wins / decided (needs = break-even win %)\n@ session · ✗ the one gate it failed · ▲▼ beyond noise"
    for b = 1 to 27
        s := s + (array.get(ev, (b * 2 + pop) * 3) > 0 ? "\n" + f_evLine(b, pop) : "")
    s
(10) Replace L2847-2850 by:
        shadowTxt = "Filtered · " + str.tostring(sh.nPlans) + " · " + f_evLine(0, 1) + " · TP3 " + str.tostring(sh.nFull) + " · exp " + str.tostring(sh.nExp)
        statsTxt = (shadowMode != "Off" ? "Saved · " : "") + str.tostring(st.nPlans) + " ideas · " + f_evLine(0, 0) + " · TP3 " + str.tostring(st.nFull) + " · exp " + str.tostring(st.nExp)
(keep the existing ` + " · ctrl " + (...)` tail on statsTxt only if evidence-2 is rejected).
(11) L2894 add `, tooltip = f_evTip(0)`, L2898 add `, tooltip = f_evTip(1)`; L230 tooltip becomes "Stats: win = TP1 before stop, of decided; needs = break-even win %. Hover a row: by model, session, gate." (105 chars).
Fallback if the budget is short: rows only (final_rows.pine: ev of 6 floats, no evN / ses / gate / hover), +118 proxy, -4 scopes.

**Effect on signals.** None directly: no gate changes. It is what tells the trader and the next round which valve to open: every '✗ gate W/N (needs Q%)' line is the price of that gate in ideas and what those ideas did; '✗ plan live' prices the one-plan slot.

**Effect on win rate.** None on the ideas. The row changes from 'win 67%' to 'win 4/6 = 67% (needs 58%)'; nothing is re-labelled, the row stops reading geometry as edge. It also exposes any change in this round that lifts win % by moving TP1 closer or the confirmation farther: needs rises with it.

**Risk.** Not compiled. Paper-checked: for..in over array.from of ints with na members (nz + modulo keep every index in 0..173, also for an unknown model name); a function ending in a for loop (f_placeRight does); tooltip on a merged cell (header row, L2865-2867); str.format_time(time, format, tz); every model string the engine assigns is in evN (a model added this round must be appended, otherwise it only counts in the row total). 'needs' is exact only for ideas that end at TP1 or the stop: stale time-outs, and scratches under 'After 1R or TP1', push win minus needs up by a few points, stop-first within a bar pulls it down about 1. The ▲▼ mark is 2 sigma per line: with about 20 lines expect roughly one false mark per chart. gen_strategy.py is unaffected (re-run it).

### evidence-2 · The ctrl column is not a matched placebo: with no edge at all the idea rows read 12-20 points above it; drop the control, 'needs' replaces it
- kind: defect · confidence: high · proxy delta: -415 · scope delta: -3 · verifier: unchecked

**Claim.** ctrl is read as 'the zone and the gates add this much' (README L144, L174), but the control enters at the arming close with the plan's distances, while an idea only counts once price has closed back beyond its zone, i.e. nearer TP1 and farther from the stop. That offset alone lifts the idea rows 12-20 points above ctrl on a tape with no edge. ctrl also pools saved and filtered ideas under the Saved row and covers only ideas armed while no other control was running.

**Evidence.** L1892-1906: `if ct.state == 0` / `ct.entry := close` / `ct.sl := d == 1 ? close - R : close + R` / `ct.tps := array.from(d == 1 ? close + tpDist : close - tpDist)`; started for shadows (L2513) and saved plans (L2535) alike; printed on the Saved row only (L2850 `" · ctrl "`). README L144: 'a gate that does not widen the Saved win rate over the control is noise'; L174: 'judge it on 30-40 decided saved ideas against the ctrl column'.
Same driftless simulation as evidence-1 (the build's lifecycle, no edge by construction): README geometry: win 61.9 %, ctrl 50.2 % (R / (R + T) = 50 %), gap +11.7; TP1 at 0.5 R: 80.2 vs 66.6, +13.6; tight 1m: 69.6 vs 49.9, +19.7; 5m: 62.3 vs 49.7, +12.6. In each case win minus needs is within about 1 point. As a threshold for adaptive gates ctrl would therefore wave everything through.

**Proposed change.** With evidence-1 in place, remove the control (built as final_p1_ctrl.pine, piece ctrl):
- delete State fields nCtrl / nCtrlWin / nCtrlLoss (L626-628) and `, nCtrl = 0, nCtrlWin = 0, nCtrlLoss = 0` in L912; delete L915 (`var Life ct = Life.new(...)`); delete the comment and f_ctStart (L1891-1906); delete both `f_ctStart(d, R, math.abs(array.get(tps, 0) - entry))` calls (L2513, L2535); delete the ` + " · ctrl " + (...)` tail of statsTxt (L2850).
- lifecycle loop L1957-1959: `for k = 0 to 1`, `Life L = k == 0 ? pl : sh`, `run = k == 0 ? (st.plState == 1 or st.plState == 2) : (sh.state == 1 or sh.state == 2)`; L1990 `[es0, res0, act0] = f_lifeStep(L)`; delete L2016-2019 (the `else if k == 2 and es != 0` branch).
- f_lifeStep: signature `f_lifeStep(Life L) =>` (L1784) and drop useFill where it was only false for the control: L1792 `held = not confirmFill or (...)`, L1794 `if ceDowngrade and not na(L.zTop) ...`, L1798 `zoneFail = confirmFill and ...`, L1799 `ceFail = ceDowngrade and L.ceHit ...`, L1801 `fullFill = noFullFill and ...`, L1809 `endState := confirmFill ? 5 : 4`, L1810 `result := confirmFill ? "Expired · stop swept before entry" : ...`, L1816 `if L.confirmN >= confirmBars`.
- L914: `var Life pl = Life.new()` (pl is a mirror: L1966-1982 copy every field the lifecycle reads before any read).
README L43, L120, L144, L174 mention ctrl / stops and need the new wording.

**Effect on signals.** none

**Effect on win rate.** None on the ideas; removes a column that overstates the edge by 12-20 points by construction.

**Risk.** The trader loses a familiar column (the README told him to judge against it), so the README text must change in the same commit. Compile: f_lifeStep has one call site; Life.new() without arguments leaves pl fields na until the mirror runs, and nothing reads pl before it. If the owners keep ctrl, evidence-1 still works (row gets 11 characters longer).

### evidence-3 · Part 2 (adaptive gates): do not build; at the samples one chart gives its decisions are noise
- kind: measure · confidence: high · proxy delta: 0 · scope delta: 0 · verifier: unchecked

**Claim.** Relaxing a gate while its refusals win at least X % over N decided, or skipping a model / session bucket below Y %, cannot be made statistically honest with 5k-20k bars. It would move signals around on sampling noise, change saved history when the chart reloads, and cost about a third of the round's size budget.

**Evidence.** Power: 108 shadows give roughly 30-55 decided (most pendings never fill; 28 % filled in the driftless simulation), spread over 5+ refusal reasons, so one or two gates reach even 12 decided on a 1m chart (5k bars = 3.6 sessions, 20k = 14.5). Telling 63 % from 58 % needs about 430 decided per bucket.
Monte Carlo (mc_adaptive.py, 20,000 charts per cell). The brief's rule (relax while wins/n >= 60 %, n >= 12): a gate whose refusals have NO edge is waived 44-53 % of the time at n = 15-40; a gate that is RIGHT (refusals 5 points below break-even) is still waived 21-38 %; the state flips 0.7-2.6 times per gate per chart. Best honest form (wins vs the bucket's own needs, switch on at z >= 1.28, off when the edge turns negative): no edge 15-23 % waived, a real +5 points 26-45 %, +10 points 39-69 %: it barely separates a real edge from none. Skip rule under the null (13 model + session buckets, all truly 58 %, Y = 45-50 %, N = 12): 64-94 % of charts skip at least one bucket by luck, removing 8-20 % of signals for nothing.
Placebo as threshold: ctrl sits 12-20 points below the idea rows with no edge (evidence-2), so it would waive every gate; a fixed % ignores that a 0.5 R TP1 wins 80 % with no edge.
Cap and slot: shadows consume neither; a waived gate's ideas do (L260 `sesIdeaCap = isStrict ? 1 : isBal ? 2 ...`, one plan at a time), so they displace later ideas of the session and the Filtered buckets overstate what waiving adds.
Drift and reload: tallies restart at the first loaded bar and the window slides, so the gate state at the live edge, and therefore which past ideas were saved, changes on reload; a decayed tally needs more samples than exist.
Alerts: the NEW IDEA text may not change (pitfall 20), so an alert could not say that a gate was waived.

**Proposed change.** None: do not build, in any preset. If overruled, the only defensible form (built for cost as final_p1_ctrl_mk_tp1_ruler_p2.pine, piece p2 of patch_final.py: +557 proxy on top of the package, 0 scopes) is: input `evAuto = input.bool(false, "Evidence gates (experimental)", group = G7, tooltip = "Waive a gate whose own refusals beat break-even by 2 σ (12+ decided); skip a model / session 2 σ below it.")`, default OFF in every preset; a per-bucket state array evS updated inside f_evIdea from the pooled saved + filtered tally (1 when z > 2 over 12+ decided, -1 when z < -2, kept until the edge changes sign); in the candidate block `waive = evAuto and gNo >= 0 and gNo != 2 and gNo == array.lastindexof(gOK, false) and array.get(evS, 20 + gNo) == 1` (sole failed gate only, never the grade floor, slot, window or cooldown), `skip = evAuto and (array.get(evS, array.indexof(evN, model)) == -1 or array.get(evS, sesIx) == -1)`, `canSave = saveSlot and (gNo < 0 or waive) and not skip and replaceOK and array.size(tps) > 0`, and `pl.gate := waive ? 20 + gNo : na` so a waived idea keeps feeding its gate's bucket (otherwise the gate can never re-engage). Wording: gate hover appends ` · waived by evidence: ✗ HTF bias`; a skipped setup reads `NO · evidence · this model / session trails break-even`. Revisit only with 100+ decided ideas per gate (a 5m chart with 20k bars, or the Strategy Tester).

**Effect on signals.** Not building avoids losing 8-20 % of signals to buckets skipped by luck and avoids ideas that appear or vanish with a reload. Signals from opening gates should come from fixed, visible changes decided on the evidence-1 hovers.

**Effect on win rate.** None expected either way: a waived no-edge gate adds ideas at the break-even rate, a wrongly skipped bucket removes ideas at the average rate.

**Risk.** The trader asked for more signals and gets no automatic loosening from this lens; the answer is the attribution hover plus fixed gate changes by the funnel / slot lenses.

### evidence-4 · Shadows, and with them the Filtered row and every tally, are switched off by a drawing option
- kind: defect · confidence: high · proxy delta: -2 · scope delta: 0 · verifier: unchecked

**Claim.** The shadow slot requires useIdeaMk, a drawing flag. With 'Mark past ideas' unticked, the Mobile checklist or the Focus view no shadow ever starts, yet the stats rows are still shown: the panel reads 'Filtered · 0' as if nothing had been refused.

**Evidence.** L2326: `shadowSlot = shadowMode != "Off" and useIdeaMk and sh.state == 0`; L289: `useIdeaMk = markIdeas and not isValue and not isLean`; L245: `isLean = isMinLay or isMobile or isFocus`. The drawing is already guarded where it happens (L1768 `if useIdeaMk` inside f_markTag). The stats rows are written whenever the layout is not Minimal (L2869 `if isMinLay` ... else ... L2892 `if showStats`), so Checklist = Mobile gives isLean -> useIdeaMk false -> shadowSlot false -> row 'Filtered · 0 · win – · TP3 – · stops 0 · exp 0' while 'Shadow ideas' is still 'Same grade or better'.

**Proposed change.** L2326: `shadowSlot = shadowMode != "Off" and sh.state == 0` (f_markTag keeps its own guard, so no tag is drawn in lean layouts).

**Effect on signals.** none (saved ideas are untouched)

**Effect on win rate.** none; the Filtered row and the hovers work in every layout

**Risk.** One extra f_lifeStep per bar in lean layouts and in the Value view (where nothing shows it). No compile risk.

### evidence-5 · A shadow that already reached TP1 keeps the only shadow slot until TP3 / breakeven, and is discarded uncounted when its zone gets saved: close shadows at TP1
- kind: defect · confidence: high · proxy delta: 3 · scope delta: 0 · verifier: unchecked

**Claim.** A shadow's win is decided at TP1 but it stays alive until its last target or the breakeven stop, with no time-out. Meanwhile no other refusal is sampled, and if the same zone is saved the shadow is deleted without a tally. Losers end at the stop and are always counted, so the Filtered win rate is biased low (the gates look better than they are) and the sample is about half of what the slot could deliver.

**Evidence.** L2014-2015: `else if k == 1 and es != 0` / `f_shEnd(es, res)`: the only way a shadow ends. After TP1 f_lifeStep moves the stop to the entry (L1840-1842) and the time-out no longer applies (L1826 `else if L.hit == 0 and bar_index - L.bar > planMaxBars`); L2326 needs `sh.state == 0` for the next shadow. L2516-2517: `if sh.state != 0 and not na(usedFvg) and not na(sh.fvg) and sh.fvg.barIdx == usedFvg.barIdx and sh.fvg.tf == usedFvg.tf` / `sh.state := 0`: no f_shEnd, no tally, no tag.
Trace under Balanced: a plan is active; a new gap Z forms in the same leg, refused as 'a plan is already active', shadow armed at Z's CE; t+5 the shadow fills, t+12 it reaches TP1 (sh.hit = 1, still running); t+14 the live plan ends; t+15 Z is still the pick of f_pickFvgRetest (not used, younger than 40 bars, close above it), the gates pass, the plan is saved on Z and L2517 deletes the shadow: a decided win is never counted.
mc_slot_bias.py (regimes 75 % / 45 %, a candidate every 25 bars, winners linger 80 bars): 26 % of refused candidates sampled, sampled win rate 1.4 points below the population; freeing the slot at TP1: 50 % sampled, bias +0.4. Busy tape: 12 % -> 29 %, bias -2.0 -> 0.0.

**Proposed change.** (a) L2014-2015: `else if k == 1 and (es != 0 or sh.hit >= 1)` / `f_shEnd(es, es == 0 ? "TP1 ✓" : res)` (f_shEnd with state 0 counts the win, draws the ✓ tag and frees the slot). (b) L2516: `if sh.state == 1 and not na(usedFvg) ...` (only a pending shadow is redundant when its zone is saved; an active one runs to its outcome). (c) drop ` + " · TP3 " + str.tostring(sh.nFull)` from shadowTxt of evidence-1 (shadows are no longer followed past TP1). Built as piece tp1.

**Effect on signals.** none on saved ideas; up to about twice as many decided Filtered ideas per chart

**Effect on win rate.** none on saved ideas; the Filtered win rate stops under-counting winners, so 'gate refusals win as often as saved ideas' is measured fairly

**Risk.** Filtered loses its TP3 figure and shadow tags stop at 'Targets hit 1/n · TP1 ✓'. The win definition is unchanged (TP1 before the stop), identical for both rows.

### evidence-6 · Saved and Filtered are not measured with the same ruler (arming-bar touch, one attempt per zone, discarded shadows still counted)
- kind: defect · confidence: medium · proxy delta: 48 · scope delta: 0 · verifier: unchecked

**Claim.** The README says a shadow is followed 'through the same lifecycle as a saved plan'. Three details differ, so the two rows compare different fill populations: a saved plan counts a tap on its arming bar, a shadow does not; a saved pending that expires re-arms on the same zone, a shadow never follows that zone again; a shadow dropped as redundant stays in 'Filtered · N'.

**Evidence.** L2531 (saved): `st.plTouched := not liveNow and (d == 1 ? low <= entry : high >= entry)` vs L1867 (shadow): `sh.touched := false`: when the arming bar already tapped the CE and closed back above the zone, the plan fills on the next holding close, the shadow needs a second tap. L1943-1944: after an unfilled expiry `st.plFvg.used := false`, so the plan re-arms next bar for a second 20-bar window (zone age up to 40 bars, L201); for shadows L2507 `dupShadow := usedFvg.barIdx == sh.lastFvgBar and usedFvg.tf == sh.lastFvgTf` blocks the zone, so retests 21-40 bars after arming exist only in Saved, and the shadow slot sits empty while that zone stays the pick. L1889 `sh.nPlans += 1` at start, L2517 `sh.state := 0` with no decrement, while a replaced plan does `st.nPlans -= 1` (L1914).

**Proposed change.** (a) L1867: `sh.touched := not liveNow and (d == 1 ? low <= entry : high >= entry)`. (b) f_shEnd, before `sh.state := 0` (L1855): `sh.lastFvgBar := state == 5 and not str.contains(result, "before entry") ? -1 : sh.lastFvgBar` (an unfilled shadow gives its zone back exactly where the saved plan does: not after 'stop swept / full fill / zone failed before entry'). (c) after `sh.state := 0` at L2517: `sh.nPlans -= 1`. Built as piece ruler.

**Effect on signals.** none on saved ideas; a few more decided Filtered ideas (late retests)

**Effect on win rate.** none; removes a difference in fill model between the two rows

**Risk.** A refused zone can be followed for up to 40 bars (two pendings), as a saved one is; it is the only candidate during that time anyway. Not mirrored (rare, left out): a saved pending also expires on a deeper sweep (L1962-1963); breaker / OTE / VP shadows are not dropped when their structure is saved later.

### evidence-7 · Decision hover: show how setups refused the same way have fared (optional)
- kind: ux · confidence: medium · proxy delta: 69 · scope delta: 0 · verifier: unchecked

**Claim.** When the panel says 'NO · against the HTF bias' the trader has no way to see, at that moment, what such refusals did on this chart; the information would sit two rows lower in a different hover.

**Evidence.** L2854: `decTip = pvFresh ? "Last complete setup · " + st.pvModel + " · " + st.pvLed + "\n" + st.pvGates + "\n" + st.pvPts : "No complete setup yet"`: gates and score points only. With evidence-1 the bucket line exists already (f_evLine).

**Proposed change.** On top of evidence-1 (built as final_p1_dec.pine, piece dec): State field `int pvGate` after pvSlot (L642) and `, pvGate = 28` in L912; `st.pvGate := 28` after L2448 (no-stop branch); move the gOK / gNo lines of evidence-1 step 7 to just after canSave (L2485) and write `st.pvGate := canSave or array.size(tps) == 0 ? 28 : gNo < 0 ? (not windowOK ? 18 : cooled ? 19 : 17) : gNo != array.lastindexof(gOK, false) ? 27 : 20 + gNo`; in f_shStart `sh.gate := st.pvGate` (replaces the sh.gate line of step 7); L2854: append `+ (st.pvGate < 28 ? "\nRefused the same way so far: " + f_evLine(st.pvGate, 1) : "")` before the final `: "No complete setup yet"`. Hover then ends e.g. 'Refused the same way so far: ✗ HTF bias 12/18 = 67% (needs 59%)'.

**Effect on signals.** None automatic; lets the trader take a refused setup by hand knowing what such refusals did.

**Effect on win rate.** none

**Risk.** Invites discretionary overrides on small samples; the line carries W/N and the ▲▼ mark so thin evidence is visible. Low compile risk (one State field, string concatenation).

**Auditor notes.** RECOMMENDATION: Part 1 only. No adaptive gates in any preset (evidence-3). Build evidence-1 + 2 + 4 + 5 + 6 together: measured +417 proxy, -4 local scopes on a private copy (base 47,519 / 521 -> 47,936 / 517). With evidence-7: +486 / -4. If the round cannot afford that, the fallback 'rows only' tier of evidence-1 + 2 + 4 + 5 + 6 measures -232 proxy / -7 scopes and still gives the honest rows.

Measured pieces (standalone on base unless stated): evidence-1 +767 / -1 (rows-only tier +118 / -4; inside it the grade buckets cost about +20 and the 'Since' date about +37); evidence-2 -415 / -3 (-399 on top of evidence-1); evidence-4 -2 / 0; evidence-5 -14 / 0 standalone, +3 on top of evidence-1; evidence-6 +48 / 0; evidence-7 +69 / 0; Part 2 as specified in evidence-3 +557 / 0. Nothing was compiled; the use-before-definition scanner reports only its known false positives on every build.

EXACT PANEL WORDING after the package:
Saved · 6 ideas · win 4/6 = 67% (needs 58%) · TP3 1 · exp 0
Filtered · 108 · win 28/45 = 62% (needs 59%) · exp 63
(a ▲ or ▼ is appended to the win part when it sits more than 2 sigma above / below needs; 'win –' while nothing is decided.)
Hover of either row:
Since 3 Nov 18:00 · TP1 wins / decided (needs = break-even win %)
@ session · ✗ the one gate it failed · ▲▼ beyond noise
IFVG Retest 9/14 = 64% (needs 60%)
@ London 3/11 = 27% (needs 58%) ▼
A+ 5/7 = 71% (needs 61%)
✗ HTF bias 12/18 = 67% (needs 59%)
✗ plan live 7/10 = 70% (needs 60%)
✗ 2+ gates 3/8 = 38% (needs 57%)
Input tooltip (Mark past ideas, 105 chars): Stats: win = TP1 before stop, of decided; needs = break-even win %. Hover a row: by model, session, gate.
README sentence for needs: the win rate at which taking every idea of the row and closing it at TP1 or the stop only breaks even, measured from the bar the idea went active; a row beats a coin flip at its own distances only when win % is above needs %.
How the trader acts on it: a ✗ gate line that wins like the Saved row (or carries ▲) is a gate that costs ideas for nothing: loosen it under ⑨ (Custom preset); a model or @ session line with ▼: skip those ideas (untick Breaker / OTE entries, narrow the trading window). Ask the trader for a screenshot of both hovers after a reload: that is the data the next round needs to decide which Balanced gate to open.

Answers to the brief not carried by a finding: shadows must run whatever 'Mark past ideas' says (evidence-4); the gate bucket is the sole failed gate, never first-failing or every-failing (evidence-1 step 7); single shadow slot: sampling bias is small (-0.1 to -2.0 points) but it halves the sample and discards running winners (evidence-5); dupShadow gives a refused zone one attempt where a saved zone gets two (evidence-6); the placebo is not a usable threshold (evidence-2); default for Balanced: off, and not built.

Files (all under /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/evidence/): patch_final.py (applies any combination of pieces p1 / rows / ctrl / mk / tp1 / ruler / dec / p2 to base.pine with exact-match assertions); built copies final_p1.pine, final_p1_ctrl_mk_tp1_ruler.pine (recommended), final_p1_ctrl_mk_tp1_ruler_dec.pine, final_rows_ctrl_mk_tp1_ruler.pine (fallback), final_p1_ctrl_mk_tp1_ruler_p2.pine (Part 2, cost only); simulations mc_needs.py, mc_needs5.py (+ mc_needs_lib.py), mc_adaptive.py, mc_slot_bias.py. The repository file /home/user/claude-code/g2s-compass/G2S_Compass.pine was not touched (still identical to base.pine).

Neighbour topics, one line each: (decision) L2852 says 'GO · limit LONG at … · wait for the fill' while the stats and the strategy build fill at a confirming close; a resting limit also takes the ideas the indicator expires as 'zone failed before entry'. (lifecycle) the panel's '1.0 R' TP1 is about 0.6 R from the confirming close and a 0.5 R TP1 about 0.2 R (needs 83 %); the 'breakeven' stop at the plan entry is a small loss for a close-filled trader. (lifecycle) VP Retest goes live at the level while the bar may already have closed past TP1 (L2422-2425): it wins on the next bar with a fill nobody gets; needs reads 100 % for it. (defects) the 'Selectivity preset' tooltip (L168) is 113 characters, over the project's 110. (diet) a direction bucket (long / short) for the hover would cost about +20 proxy if wanted.

---

## Lens: decision (8 findings, not verified)

### decision-1 · The real entry moment is silent: add an ENTRY alert on the bar a pending plan activates
- kind: both · confidence: high · proxy delta: 23 · scope delta: 0 · verifier: unchecked

**Claim.** The only plan alert fires when a plan is SAVED. Under the default fill model the entry happens later, on a confirmation close, and nothing announces it. A trader away from the screen can only rest a limit at the alerted price, which is not the trade the Stats row counts.

**Evidence.** L2909-2913: `if newPlan` ... `alert("NEW IDEA · G2S " ... + (st.plState == 2 ? "ACTIVE" : "Pending"), alert.freq_once_per_bar_close)` is the only alert() call in the file; L2920 `alertcondition(newPlan, "G2S · Trade plan ready", ...)`. Activation is decided in f_lifeStep L1814-1819 (`else if L.touched and held` ... `L.state := 2` ... `activated := true`) and the caller only redraws (L2005-2006 `if act` / `drawPlanNow := true`). Fill rule L1792: `held = ... close > math.max(L.entry + confirmDistAtr * atrRisk, nz(L.zTop, L.entry))`; confirmFill is a raw input (L214, default on, read in every preset), confirmBars = 1 under Balanced (L271).
Worked example (README geometry, NQ 1m, ATR 10, 5m ATR 25): wick 21400.00, gap 21425.00-21432.00, entry (CE) 21428.50, SL 21397.50, TP1 21460.00. Alert: 'NEW IDEA ... Entry 21428.50 · SL 21397.50 · TP1 21460.00 · Pending'. Bar A: low 21427.75, close 21430.25: touched, not held (needs a close > 21432.00), nothing changes. Bar B closes 21436.50: plan ACTIVE, no alert. Or bar B closes 21424.50 (< far edge 21425.00): 'Expired · zone failed before entry' (L1811-1813), no alert either.
Model check, not market data: Monte Carlo of f_lifeStep on a driftless random walk (scratch mc_fill.py, 4 geometries x 40,000 paths): 15-18 % of pending plans activate; a limit resting at the alerted entry fills on 41-43 % of them and 55-64 % of those fills are booked 'Expired' (no stats entry); the limit reader's TP1-before-stop rate is 49-52 % where the Stats row prints 61-75 % on the same paths.

**Proposed change.** Three edits, no new scope.
1) After L1953 `drawPlanNow = false` add the global `planGo = false`.
2) Lifecycle loop, inside `if act` (L2005), after `drawPlanNow := true` add `planGo := true`.
3) Alerts (L2909-2913): `if newPlan` -> `if newPlan or planGo`; in the alert text replace the literal `"NEW IDEA · G2S "` by `(newPlan ? "NEW IDEA" : "ENTRY") + " · G2S "` and `f_price(st.plEntry)` by `f_price(planGo ? close : st.plEntry)`. Nothing else changes, so a saved plan produces the same bytes as today.
Message on the activation bar: `ENTRY · G2S Bull · LONG · Grade A · Liquidity Inversion · FVG Retest (Price-action-led) · NQ1! 1m · Entry 21436.50 · SL 21397.50 · TP1 21460.00 · ACTIVE` (Entry = the confirmation close, the price the trader can actually get). Plans saved live (VP models) keep their single 'NEW IDEA ... ACTIVE'.
README 'Alerts' (L22-30): NEW IDEA ... Pending = get ready, do not rest an order; ENTRY ... ACTIVE = enter at market now with the SL / TP in the message.

**Effect on signals.** Saved-idea count unchanged. Every activation becomes an actionable real-time signal: today none of the pending-plan entries is alerted, and every default FVG / IFVG / Breaker / OTE plan is pending first.

**Effect on win rate.** Displayed: none. Realized: a trader who acts on ENTRY takes exactly the trades the Stats row counts. The literal limit reader today realizes roughly 10-25 points less than the displayed rate in the no-edge model (49-52 % vs 61-75 %), because more than half of his fills are the ones the engine expires.

**Risk.** TradingView alerts run a snapshot of the script: the alert must be re-created after the update, and 'Any alert() function call' then also delivers one ENTRY message per activation. NEW IDEA must stay byte-identical: verify that the prefix expression and `planGo ? close : st.plEntry` reduce to the old literals when newPlan (planGo and newPlan cannot both be true: an active plan shuts the save slot, L2325). Compile risk low: a plain global bool reassigned inside the global lifecycle block, exactly like drawPlanNow.

### decision-2 · Decision row says 'GO · limit LONG at X · wait for the fill' while the engine fills on a confirmation close: reword to PENDING -> GO -> LIVE -> END
- kind: winrate · confidence: high · proxy delta: 158 · scope delta: 0 · verifier: unchecked

**Claim.** For a pending plan the row prints a green GO and tells the trader to rest a limit, but the engine (and the G2S checklist) enters on a touch plus a close back beyond the zone. Once the plan is active the row gives no price at all, and when it ends the row silently returns to scanning.

**Evidence.** L2852: `st.plState == 2 ? "GO · " + ... + " active · " + ... + "manage to the targets" : st.plState == 1 ? "GO · limit " + ... + " at " + f_price(st.plEntry) + " · wait for the fill"`; L2853 colours every 'GO' green. L2039 comment: '(a resting limit at the CE)'. Against that: L1792 (close beyond max(entry + 0.1 x atrRisk, zone near edge)), L1808-1813 (a stop wick or a close through the far edge before activation = 'Expired', not a loss), README L77 ('a wick to the stop before activation is a miss, not a loss, because no fill was taken').
Checklist (cl3.txt, both models): 'Did candle close outside, respecting the FVG? Once confirmed, that's your entry area'. Original guide (ug.txt L338-341): 'ENTRY DOES NOT MEAN ENTER NOW ... Pending means a saved reference exists but has not activated. Live means the saved entry reference activated'.
Same example as decision-1: on bar A the resting limit is filled at 21428.50 while the row still says 'wait for the fill'; when bar B closes 21424.50 the plan is gone, the row reads 'WAIT · no zone retest yet' and the trader is long with nothing on the panel. In the no-edge model of that example the fills the engine never books win about 39 % (limit fills overall 48.5 %, booked ones 60.5 %).

**Proposed change.** Table block, before L2852 add:
`side = st.plDir == 1 ? "LONG" : "SHORT"`
`trig = not confirmFill ? st.plEntry : st.plDir == 1 ? math.max(st.plEntry + confirmDistAtr * atrRisk, nz(st.plZTop, st.plEntry)) : math.min(st.plEntry - confirmDistAtr * atrRisk, nz(st.plZBot, st.plEntry))`
In L2852 replace the first two branches (from `st.plState == 2 ?` up to and including `" · wait for the fill" :`) by:
`st.plState == 2 ? (bar_index - st.plBar <= 1 ? "GO · " : "LIVE · ") + side + " at " + f_price(st.plEntry) + " · SL " + f_price(st.plSl) + (st.plBe ? " BE" : "") + (st.plHit < array.size(st.plTps) ? " · next TP" + str.tostring(st.plHit + 1) + " " + f_price(array.get(st.plTps, st.plHit)) : "") : st.plState == 1 ? (confirmFill ? "PENDING · " + side + (st.plTouched ? " · touched, enter on a close " : " · touch " + f_price(st.plEntry) + ", then close ") + (st.plDir == 1 ? "> " : "< ") + f_price(trig) : "GO · limit " + side + " at " + f_price(st.plEntry)) : resultFresh and bar_index - st.plEndBar <= 1 ? "END · " + st.lastResult :`
L2853 -> `decCol = st.plState == 2 or str.startswith(decTxt, "GO") ? okCol : str.startswith(decTxt, "NO") ? bearCol : warnCol`.
Rows produced (NQ prices, at most 60 characters):
`PENDING · LONG · touch 21428.50, then close > 21432.00` (amber)
`PENDING · LONG · touched, enter on a close > 21432.00` (amber)
`GO · LONG at 21436.50 · SL 21397.50 · next TP1 21460.00` (green; the activation close and the bar after it)
`LIVE · LONG at 21436.50 · SL 21436.50 BE · next TP2 21481.25` (green)
`END · Setup Invalid · SL hit` / `END · Expired · zone failed before entry` (amber, one bar)
and, when 'Pending entry needs a close back' is off (a touch fills): `GO · limit LONG at 21428.50` (green).
The GO / LIVE price assumes st.plEntry is the fill once active (decision-3a); the fallback is in notes. README L13, L42, L52, L161 take the new words.

**Effect on signals.** None on saved ideas. The trader stops taking the fills the engine never books (55-64 % of limit fills in the model): fewer trades, but only the counted ones.

**Effect on win rate.** Displayed: none. Realized: puts the trader on the Stats row's own definition of a trade (see decision-1); the unbooked limit fills are the weak half by selection (about 39 % vs 60 % for the booked ones in the README example, no-edge model).

**Risk.** `trig` repeats f_lifeStep's `held` test (L1792): if the lifecycle lane changes the fill rule both must change (a shared helper f_fillLvl(d, entry, zTop, zBot) used by both costs about 0 proxy and +1 scope). The close above `trig` is necessary, not sufficient (TP1 first, a stop wick or a zone failure on that bar still cancel), so the instruction is 'act when the row turns GO / the ENTRY alert arrives', which happens on the same close. 'GO' shows for one bar only; later readers see LIVE and are not told to chase. Compile risk low (string ternaries; array.get guarded by the size test as on L2859).

### decision-3 · R and the TP1 distance are measured from a price nobody gets; with zero edge the fill model itself prints win 61-76 %
- kind: defect · confidence: high · proxy delta: 59 · scope delta: 0 · verifier: unchecked

**Claim.** After a confirmation fill every R on the panel (preview, TP rows, TP tabs, boxes, tags) is still measured from the limit price, while the only realizable entry is the activation close (the strategy build enters there). The win rate of the later, worse entry is shown next to the R of the earlier, better one, and that pair cannot be realized by anyone. VP Retest is saved ACTIVE at a level price that only traded before the signal existed, so its TP1 can lie behind the confirming close.

**Evidence.** L2857-2861: preview from st.plEntry / st.plR; L2891 TP rows `math.abs(tp - st.plEntry) / st.plR`; L2279 TP tabs the same; f_lifeStep never touches L.entry at activation (L1816-1819). gen_strategy.py: 'Enters at the close of the bar on which a plan becomes ACTIVE'.
Example: the fill at 21436.50 has risk 39.0 (panel 31.0) and TP1 +23.5 = 0.60R (panel 1.02R).
No-edge Monte Carlo (scratch mc_fill.py / mc_fill2.py; columns: shown TP1 R | Stats-row win % | fill slip in R | real TP1 R | placebo 'ctrl' win %):
A 1m NY, README example: 1.02R | 61 % | 23 % | 0.65R | 49 %
B 1m NY, 2.2-ATR leg (CE 11, gap 9-13, SL -2.5, TP1 22): 0.81R | 75 % | 39 % | 0.32R | 55 %
C 5m (CE 46, gap 40-52, SL -6.25, TP1 90): 0.84R | 69 % | 28 % | 0.45R | 55 %
D 1m overnight (CE 6, gap 5-7, SL -1, TP1 12): 0.86R | 72 % | 34 % | 0.41R | 54 %
Real expectancy is zero in all four; the panel implies +0.22 to +0.36 R per idea. The trader's own 'Saved 67 % / Filtered 63 %' sits inside this zero-edge band and well above the 49-55 % the ctrl column prints by construction. On IG overnight (case D) the real TP1 is 3.7 points against 9.3 points of risk: with a 1.5-point spread a win is +2.2 and a loss -10.8, break-even 83 %.
VP Retest: L2422 `entry := model == "VP Hold" ? close : L0`, L2425 `liveNow := true`, targets only need `L > entry` and 0.5R from the entry (f_candidates L2135, f_tpOk L2160). Example: PD VAL 21400.00, retest bar low 21397.00, close 21404.50 -> entry 21400.00, SL 21394.50, R 5.5; DEV VAL at 21403.25 qualifies (3.25 >= 2.75) and becomes TP1 below the close; the next bar's high credits a 'win' the alert reader could never take.

**Proposed change.** (a) f_lifeStep, activation branch, after L1819 `activated := true` add:
`L.entry := useFill and confirmFill ? close : L.entry`
`L.R := math.abs(L.entry - L.sl)`
The mirror-back (L1996, L1999) already carries both to st.plEntry / st.plR, so the entry line, risk / reward boxes, TP tabs and rows, the tag hover, the breakeven stop and the strategy's breakeven all become those of the real fill.
(b) L2422 -> `entry := close` (VP Retest live at the confirming close, like VP Hold).
(c) Plan preview priced at the close the plan needs (pending) or at the fill (active), on three lines. L2857 -> `pvE = planLive ? (st.plState == 2 ? st.plEntry : trig) : st.pvEntry` (`trig` from decision-2); L2860 -> `pvRisk = planLive ? st.plR + math.abs(pvE - st.plEntry) : math.abs(pvE - pvS)`; in L2861 replace `"\nE " + f_price(pvE)` by `"\nE " + (st.plState == 1 and confirmFill ? (pvD == 1 ? "≥ " : "≤ ") : "") + f_price(pvE)` and `" · TP1 " + f_price(pvT) + (na(pvS) ? "" : " (" + str.tostring(math.abs(pvT - pvE) / pvRisk, "#.##") + "R)")` by `"\nTP1 " + f_price(pvT) + (na(pvS) ? "" : " (" + str.tostring(math.abs(pvT - pvE), "#.##") + " · " + str.tostring(math.abs(pvT - pvE) / pvRisk, "#.##") + "R)")`.
Preview while pending: `LONG · FVG Retest · A 4/11` / `E ≥ 21432.00 · SL 21397.50 (34.5 · 3.5 ATR)` / `TP1 21460.00 (28 · 0.81R)`; after the fill: `E 21436.50 · SL 21397.50 (39 · 3.9 ATR)` / `TP1 21460.00 (23.5 · 0.6R)`.
Measured: (a) +17, (b) -12, (c) +54. README L155 (worked example 'TP1 = the leg high at 1.0 R') and L77 / L144 ('like a resting limit order') need correcting.

**Effect on signals.** (a) and (c): none. (b): a VP Retest whose only targets lie between the level and the confirming close is no longer saved (few ideas).

**Effect on win rate.** Displayed win % unchanged by (a) and (c); the R printed next to it falls to the real value (0.3-0.65R at TP1 in the model instead of 0.8-1.0R). (b) removes phantom VP Retest wins, so that model's displayed win % can only fall. This is the round's guard against flattering: any change that enters later or puts TP1 nearer raises the displayed win % mechanically, and with R measured at the fill the trader sees what it costs.

**Risk.** (a) breakeven after TP1 becomes the real fill instead of the limit price: more breakeven exits before TP2 / TP3 (TP3 % falls, TP1 win % unchanged). 'TP1 minimum (R)' and 'last target ≥ (R)' are no longer guaranteed from the fill; whether to re-pick targets or refuse such fills is the lifecycle lane's call (it proposes the same two lines: implement once). (c) the preview grows from two to three lines and becomes narrower. Compile risk low: two assignments inside an existing branch; f_lifeStep still ends with its tuple.

### decision-4 · Nothing is alerted after the entry (TP1 / breakeven, stop, final target, timeout), and a timed-out plan is headed 'Expired' while the position is still open
- kind: ux · confidence: high · proxy delta: 94 · scope delta: 0 · verifier: unchecked

**Claim.** After the entry the trader must bank TP1 and move the stop to match the Stats row's 'win', and must flatten when a plan times out to match its 'exp', but no alert says so. The header files a timeout under the same 'Expired' as a pending plan that never filled.

**Evidence.** Only alert: L2913. Events exist in f_lifeStep and are silent: targets L1830-1839, breakeven move L1840-1842 (`L.be := true` / `L.sl := L.entry`) with f_planBe (L1946) only moving the line, stop L1823-1825, timeout L1826-1828 (`endState := 5` / `result := "Stale · timed out"`). Header L2830 prints " · Expired" for every state 5, i.e. for an unfilled pending, for a timed-out ACTIVE plan and for a 1R scratch. gen_strategy.py flattens when the plan ends (`strategy.close("G2S", comment = "plan ended")`), so the books assume the trader exits at that close. In the no-edge model about 2 % of activations end stale in NY hours.

**Proposed change.** Reuses the single alert call site of decision-1 (no new scope).
1) After `planGo = false` add the global `planEv = ""`.
2) After L1964 `beBefore = st.plBe` add `hitBefore = st.plHit`.
3) Immediately before L2010 `if k == 0 and es != 0` add:
`unfilled = str.startswith(res, "Expired")`
`planEv := k != 0 or (es == 0 ? st.plHit == hitBefore : unfilled and confirmFill) ? planEv : es == 0 ? "TP" + str.tostring(st.plHit) + " ✓" : unfilled ? "CANCELLED" : "CLOSED"`
4) Alert block: condition `if newPlan or planGo or planEv != ""`; prefix `(newPlan ? "NEW IDEA" : planGo ? "ENTRY" : planEv) + " · G2S "`; last term `(st.plState == 2 ? "ACTIVE" : "Pending")` -> `(st.plState == 2 ? "ACTIVE" : st.plState == 1 ? "Pending" : st.lastResult)`.
5) L1828 `"Stale · timed out"` -> `"Stale · timed out · exit"` (shown in the Entry Model row, the END row, the tag hover and the alert).
Messages: `TP1 ✓ · G2S Bull · LONG · ... · Entry 21436.50 · SL 21436.50 · TP1 21460.00 · TP2 21481.25 · ACTIVE` (the SL field is the stop after the breakeven move), `CLOSED · ... · Setup Invalid · SL hit`, `CLOSED · ... · Breakeven · stopped at entry after TP1`, `CLOSED · ... · TP3 ✓ · Complete`, `CLOSED · ... · Stale · timed out · exit`; and only when a touch fills (confirmFill off, an order is resting): `CANCELLED · ... · Expired · no activation`.

**Effect on signals.** None.

**Effect on win rate.** Displayed: none. Realized: the Stats row's 'win' is TP1 before the stop and its 'exp' includes timeouts closed at the market; the trader only gets those results if he banks at TP1, moves the stop when told, and flattens on a timeout.

**Risk.** Two to four messages per traded idea instead of one (the entries-only condition of decision-7 is the quiet alternative). When a plan is stopped and the opposite plan is saved on the same bar only the NEW IDEA is sent (one call site; the stop is implied). In the default mode a pending plan that dies is not announced, to avoid a ping for roughly five of six ideas; delete `and confirmFill` to announce them always. The NEW IDEA text is unchanged because a saved plan is in state 1 or 2. 'Stale · timed out' is not compared anywhere (only the 'Expired...' strings are, L1916 / L1943).

### decision-5 · Stale 'NO · a plan is already active' right after the plan ended; slot refusals should never linger and the window / cooldown wording exists twice
- kind: defect · confidence: high · proxy delta: -96 · scope delta: 0 · verifier: unchecked

**Claim.** A slot-type refusal recorded while a plan was live is shown as the Decision on the bar that plan ends, and for as long as a quiet period or the cooldown keeps the slot shut: the row reads 'NO · a plan is already active' under a header that says the plan is over.

**Evidence.** L2852: `pvFresh and st.pvBlock != "" and st.pvDir == dirNow and not (st.pvSlot and saveSlot) ? "NO · " + st.pvBlock`. L2325: saveSlot contains `(nz(st.plEndBar, -1) != bar_index or ...)` and `windowOK and not cooled`, so it is false on the end bar, in quiet periods (first 5 min of a session, 15 bars after a two-sided sweep, 15:45-16:00) and under cooldown. L2492 `st.pvSlot := not saveSlot`, L2499 `st.plState == 2 ? "a plan is already active"`.
Trace: bar 105, plan A (long) active, a second complete long candidate is evaluated -> pvBar 105, pvSlot true, pvBlock 'a plan is already active'. Bars 106-110: no complete candidate. Bar 111: plan A is stopped in the lifecycle loop (plEndBar 111), saveSlot is false, so at that close and through bar 112 the panel shows header 'Grade A · Invalid', Entry Model '... Setup Invalid · SL hit' and Decision 'NO · a plan is already active'. The chain's own live branches (`cooled ? ...`, `not windowOK ? ...`) are never reached while the stale text wins.

**Proposed change.** 1) After L2323 `newPlan = false` add the global `slotWhy = not windowOK ? (quietNow ? "quiet period (open / review / close)" : "outside the trading window") : cooled ? "cooldown after a stop-out" : ""`.
2) L2499: replace `not windowOK ? (quietNow ? "quiet period (open / review / close)" : "outside the trading window") : cooled ? "cooldown after a stop-out" : "same bar as the last result"` by `slotWhy != "" ? slotWhy : "same bar as the last result"`.
3) L2852: `not (st.pvSlot and saveSlot)` -> `not st.pvSlot`, and replace `cooled ? "NO · cooldown after a stop-out" : not windowOK ? "NO · " + (quietNow ? "quiet period (open / review / close)" : "outside the trading window") :` by `slotWhy != "" ? "NO · " + slotWhy :`.
Gate refusals (grade, bias, floor, cap, ...) still stay readable for 'Show result for' bars; slot refusals are shown live from the chain or not at all.

**Effect on signals.** None.

**Effect on win rate.** None.

**Risk.** When a quiet period and the cooldown apply together the row now names the quiet period (the order pvBlock already used) instead of the cooldown. slotWhy must sit below `cooled` (L2322) and above the candidate block. No behaviour change in the engine.

### decision-6 · 'WAIT · value context, no retest / hold yet' promises an entry the engine cannot produce after a continuation cross
- kind: ux · confidence: high · proxy delta: 56 · scope delta: 0 · verifier: unchecked

**Claim.** After a VAH break up or a VAL break down (Value Continuation) there is no VP Retest / VP Hold model at all; the only plan the engine can build is an FVG Retest after a displacement. The row tells the trader to wait for a retest or hold of the level, which then happens and yields nothing.

**Evidence.** L1210: `newKind := (lvl == "VAL" and up) or (lvl == "VAH" and dn) or lvl == "POC" ? "Rotation" : "Continuation"`. L1240: `if st.vpKind == "Rotation"` guards both `st.vpModel := "VP Retest"` and `"VP Hold"`. The only other path under a VP context is L2363: `else if not na(f3) and (paCtx or (st.swDir != d and st.reactOK and st.reactDir == d and legOK))` -> 'FVG Retest'. L2852 prints the same text for both kinds: `st.vpDir == dirNow and st.swDir != dirNow ? "WAIT · value context, no retest / hold yet"`. The original guide agrees with the engine ('a VAH/VAL break alone is not enough').

**Proposed change.** L2852: replace the literal `"WAIT · value context, no retest / hold yet"` by `(st.vpKind == "Rotation" ? "WAIT · value context, no retest / hold yet" : "WAIT · value breakout, needs an FVG retest")`.

**Effect on signals.** None.

**Effect on win rate.** None.

**Risk.** None beyond wording; a string ternary inside the existing chain.

### decision-7 · Entries-only alert condition for traders who want one ping per trade
- kind: ux · confidence: high · proxy delta: 103 · scope delta: 0 · verifier: unchecked

**Claim.** 'Any alert() function call' cannot be filtered by message type, and the classic 'G2S · Trade plan ready' condition fires at the save, not at the entry; there is no condition for the moment a plan becomes ACTIVE.

**Evidence.** L2915-2920: six alertcondition() entries (sweep, reaction, three SMT, plan ready); none on activation. The script has no plot(), so a condition message can carry only built-in placeholders; {{close}} on the activation bar is the fill price.

**Proposed change.** Append as the last line of the file, at column 0 and on one line (gen_strategy.py strips lines matching ^alertcondition): `alertcondition(planGo or (newPlan and st.plState == 2), "G2S · Plan entry (ACTIVE)", "G2S Compass: plan ACTIVE on {{ticker}} {{interval}} at {{close}}")`. Needs `planGo` from decision-1. No existing title or text is touched.

**Effect on signals.** None on the count; lets a trader route real entries (pending plans that activated plus plans saved live) to their own sound or webhook.

**Effect on win rate.** None.

**Risk.** One more plot slot (7 of 64). Optional: drop it first if the round's budget is tight, the ENTRY alert() of decision-1 already carries the information.

### decision-8 · Text diet in the panel block pays for part of the above; the Plan preview hover should describe the live plan
- kind: diet · confidence: high · proxy delta: -78 · scope delta: 0 · verifier: unchecked

**Claim.** Four WAIT texts and two hover prefixes are longer than they need to be, and while a plan is live the Plan preview's hover shows the confluence points of whichever candidate was evaluated last, not of the plan in the row.

**Evidence.** L2852 literals `"WAIT · two-sided sweep, let it resolve"`, `"WAIT · no liquidity sweep or value context yet"`, `"WAIT · sweep in, no displacement / reversal yet"`, `"WAIT · no structure shift (CISD / MSS) yet"`; L2831 and L2854 both carry `"Last complete setup · "` and `"No complete setup yet"`. L2886: `f_add("Plan preview", pvTxt, pvCol, pvFresh ? st.pvPts : "")` while pvTxt itself is built from st.pl* when planLive (L2856-2861).

**Proposed change.** Literal replacements: `"WAIT · two-sided sweep"`, `"WAIT · no sweep or value context yet"`, `"WAIT · no displacement / reversal yet"`, `"WAIT · no shift (CISD / MSS) yet"`; `"Last setup · "` and `"No setup yet"` (two occurrences each). L2886 tooltip -> `planLive ? st.plPts : pvFresh ? st.pvPts : ""`. Measured -82 for the strings, +4 for the tooltip.

**Effect on signals.** None.

**Effect on win rate.** None.

**Risk.** None (strings only; the sweep and reaction rows above the Decision already show which step is ticked).

**Auditor notes.** BUDGET (measured on private copies with scopes.sh and proxy.py, base 47,519 / 521): decision-1 +23, -2 +158, -3 +59, -4 +94, -5 -96, -6 +56, -7 +103, -8 -78. All eight together +319 proxy and 0 scopes (47,838 / 521); without the optional alertcondition (decision-7) +216 and 0 scopes (47,735 / 521). scan.py reports no new undefined or used-before-definition names. Nothing was compiled; the repository file was not touched.

DEPENDENCIES: decision-2 prints st.plEntry as the fill, which is true only with decision-3a (and 3b for VP Retest). If the re-base is rejected, add `float plFill` to type State (after pvSlot, L642), set `st.plFill := close` after `drawPlanNow := true` in `if act` (L2006) and after `st.plCeHit := false` in the save block (L2533), and print st.plFill in the GO / LIVE row and as pvE of an active plan: +8 proxy, but TP tabs, TP rows, boxes and tags then stay limit-based. decision-3c and decision-7 need `trig` and `planGo` from decisions 2 and 1. Any new alertcondition must stay at column 0 on one line (gen_strategy.py); alert() stays in the strategy build.

WHAT EACH STATE SHOWS TODAY: refused = 'NO · gate' + preview + dotted idea, no alert (fine). Pending = green 'GO · limit ... wait for the fill' + NEW IDEA alert (wrong instruction). Activated = 'GO · LONG active · manage to the targets', no alert. TP1 / breakeven = 'TP1 ✓' in the row and a 'BE' tab, no alert. Stop / timeout / pending expiry = the row returns to scanning (or the stale NO of decision-5), result only in the Entry Model row and header, no alert. Checked and left alone: the '· BE' header is correct (state 4 with plBe only happens after TP1, a counted win); the gate hover marks the slot correctly.

NEIGHBOUR TOPICS, one line each:
- Evidence: with zero edge this fill model prints 61-76 % for Saved and Filtered and 49-55 % for ctrl, so the trader's 67 % / 63 % is not evidence of an edge and 'Saved beats ctrl' is true by construction; the control must share the fill and the Stats row needs the payoff measured at the fill next to win %.
- Lifecycle: the lifecycle scratch proposes the same fill re-base and VP Retest change (plus re-picking targets at the fill and removing the 'target first' churn); decisions 1-4 work with or without them. A plan whose TP1 already lies under the current price is born dead and re-arms, repeating NEW IDEA for one zone.
- Lifecycle: with 'Pending entry needs a close back' off, the model books 2.2 times more entries (40-42 % of pending plans instead of 15-18 %) at 49-53 % with the R shown; that is the honest trade between more signals and a higher win rate, and the reworded row adapts to either setting.
- Slot / funnel: I did not propose alerts for shadow (Filtered) ideas; their 63 % carries the same inflation, so more pings for unproven setups would not be honest.
- Not proposed, minor: the dotted 'not saved' idea stays 30 bars even after its stop traded, and it is drawn at arming, before any retest, so README L187 ('the original would be in this trade') overstates it.

README lines that contradict the fill model and need rewriting after this round: L22-30 (alerts), L42 and L52 and L161 (Decision row wording), L77 and L144 ('like a resting limit order'), L155 (worked example R). The trader must re-create the TradingView alert after updating, because alerts run a snapshot of the script.

FILES (scratch only): /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/decision/final2.py and final.py (patch harness, they import apply3.py, apply4.py, apply5.py in the same folder), /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/decision/z_final2_all.pine and z_final2_core.pine (patched copies of base.pine), /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/decision/mc_fill.py and mc_fill2.py (the no-edge Monte Carlo of f_lifeStep; a driftless random walk, not market data).

---

## Lens: diet (10 findings, not verified)

### diet-1 · 49 literals written 2-30 times each become one const string apiece (always applied last)
- kind: diet · confidence: high for the proxy and for compiling; medium that the compiled size falls by the same amount · proxy delta: -1408 · scope delta: 0 · verifier: unchecked

**Claim.** Option labels and model / family / reason tags are written out again at every comparison ("VP-led" 15 times, "Off" 30, "Pending at the IFVG (retest)" 6). Under the project's size rule every copy costs its full length. Declared once and referenced by name, the file is 1,408 proxy units smaller after the other cuts (1,730 on the base file alone) and no value changes.

**Evidence.** Base file: 21,241 string characters, 9,586 of them tooltips. Repeats with line numbers: "Pending at the IFVG (retest)" at 209 (twice), 277, 2369, 2405, 2552 = 6 x 28 = 168 chars; as a constant 28 + 4 declaration tokens + 6 names = 38 (-130). "VP-led" x 15 (1880, 1938, 1940, 2197, 2222, 2236, 2237, 2238, 2419, 2433, 2472, 2501, 2548, 2554, 2881); "Off" x 30; "Structure (sweep wick → pivot → gap)" x 3 (178 twice, 2407); "IFVG Close" x 7; "Breaker Retest" x 5; "Value Rotation" x 4. The file already uses the idiom: line 27 `const string G1 = "① Display"`, then `group = G1` on 12 inputs. Constant names are legal where the literals stand: input.string takes a 'const string' defval and a 'tuple of const string values' for options (reference JSON on disk); the Pine style guide on disk writes `input.string(SIZE_NORMAL, "Size", options = [SIZE_LARGE, SIZE_NORMAL, SIZE_SMALL])`; a switch case is `<expression> => <local_block>`. Measured with proxy.py on a private copy: after diet-2…8 string chars -1,782, tokens +374 (49 declarations plus the names), net -1,408; alone on the base file -2,146 / +416 = -1,730.

**Proposed change.** Run /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d1_const.py as the LAST edit of the round (other patches quote these literals in their anchors). What it does: for every literal of its NAMES table that occurs at least twice as a complete string token outside comments, outside `tooltip = "…"` arguments and outside lines containing alert( or alertcondition(, and whose hoist saves at least 12 units, it (1) inserts `const string <NAME> = "<literal>"` directly under line 24 `const string TZ = "America/New_York"` and (2) replaces each such token by <NAME>. It re-counts on the file it is given, so literals added or removed by other lenses need no change to the script. On the base file after diet-2…8: 49 constants, the largest SR_STRUCT, LED_VP, HB_VALUE, QF_EXT_VPPASS, PS_BAL, IFVG_PEND, OFF, M_BREAKER, BT_HTF_IFVG, MSS_10BAR, VA_CLASSIC, M_IFVG_CLOSE, TL_BLOCK, GS_RESP, FAM_ROT. Old → new examples: line 209 `ifvgCloseModeIn = input.string("Pending at the IFVG (retest)", "IFVG Close entry", options = ["Pending at the IFVG (retest)", "At the inversion close (original)"], …` → `ifvgCloseModeIn = input.string(IFVG_PEND, "IFVG Close entry", options = [IFVG_PEND, "At the inversion close (original)"], …`; line 1938 `if st.plLed == "VP-led"` → `if st.plLed == LED_VP`; line 2407 `"Structure (sweep wick → pivot → gap)" => f_structStop(d, entry, farEdge)` → `SR_STRUCT => f_structStop(d, entry, farEdge)`.

**Effect on signals.** none: every option, comparison, panel text, tag and alert text is character-identical.

**Effect on win rate.** none.

**Risk.** Compile risk low: constants as defval / options / switch cases are documented and the file already does it for groups. Size-model risk: the proxy saving is certain, the real one is not. If TradingView folds a constant back into each use, the compiled size simply does not change (it cannot grow). Count it as proxy budget; the token cuts (diet-2, 3, 4, 7) are the proven headroom. Merge risk: it must run after every other edit, otherwise their anchors stop matching.

### diet-2 · HTF feed: request only what is read, process each slot where it is requested
- kind: diet · confidence: high · proxy delta: -424 · scope delta: -1 · verifier: unchecked

**Claim.** Every HTF slot requests high[2] and low[2], which f_htfProcess never reads, and the nine requested values travel through 54 named globals, nine arrays and nine array.get calls before they reach the one function that uses seven of them.

**Evidence.** Lines 359-380, f_htfReq: `request.security(syminfo.tickerid, tf, [high[1], low[1], close[1], high[2], low[2], close[2], high[3], low[3], time[1]], lookahead = barmerge.lookahead_on)`. Lines 382-387 copy the result into 54 globals (`[h1a, l1a, c1a, h2a, l2a, c2a, h3a, l3a, t1a] = f_htfReq(htfTf1, htfOn1)` … six times), lines 1680-1688 into nine arrays (`htfH2 = array.from(h2a, h2b, h2c, h2d, h2e, h2f)` …), line 1690 reads them back with nine array.get calls inside `for k = 1 to 6`. f_htfProcess (1656-1678) reads h1, l1, c1, c2, h3, l3, t1 only: `gapB = l1 - h3`, `gapS = l3 - h1`, `c2 > h3` / `c2 < l3`, `f_fvgUpdate(arr, true, c1)`, `newBar = t1 != prevT`; h2 and l2 appear nowhere in its body. Each of the 54 globals occurs exactly twice in the file (its declaration and its array.from). Token arithmetic (proxy.py): lines 359-387 = 335, lines 1680-1690 = 235, the f_htfProcess header loses 6, the replacement is 152 → -424, and one `for` scope goes. Shapes already in the last build that compiled (hist 3bb6285): a request.security inside an `if` inside a function (f_htfReq) and a function that ends in an `if` whose last statement is a void call (f_edgePush). Docs on disk: 'Scripts that allow dynamic requests … can call request.*() functions directly within the scopes of conditional structures'.

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d2_htf.py, three anchored replacements, each anchor unique. (1) Delete lines 358-388: the comment `// HTF candles for the FVG map: last three *completed* bars of each slot timeframe.`, the whole f_htfReq function and the six `[h1a, …, t1a] = f_htfReq(htfTf1, htfOn1)` … `[h1f, …] = f_htfReq(htfTf6, htfOn6)` lines. (2) Line 1656 `f_htfProcess(int k, float h1, float l1, float c1, float h2, float l2, float c2, float h3, float l3, int t1) =>` → `f_htfProcess(int k, float h1, float l1, float c1, float c2, float h3, float l3, int t1) =>` (body untouched). (3) Replace lines 1680-1690 (the nine `htfXX = array.from(…)` lines and the loop) by:
f_htfSlot(int k, string tf, bool enabled) =>
    if enabled and useHtf and timeframe.in_seconds(tf) > chartSec
        [h1, l1, c1, c2, h3, l3, t1] = request.security(syminfo.tickerid, tf, [high[1], low[1], close[1], close[2], high[3], low[3], time[1]], lookahead = barmerge.lookahead_on)
        f_htfProcess(k, h1, l1, c1, c2, h3, l3, t1)

f_htfSlot(1, htfTf1, htfOn1)
… one line per slot …
f_htfSlot(6, htfTf6, htfOn6)
Same guard, same request per call site (six call sites, as today, none in a loop), same seven values into f_htfProcess on the same bar. A slot that is off used to run f_htfProcess with na values, whose only effect was `array.set(htfLastT, k - 1, na)` on an element that is na from its declaration (line 1566) and is never written otherwise for that slot. Minimal fallback (apply_diet.py --htf-min: -112 proxy, 0 scopes): keep the plumbing and delete only h2 / l2 from the request tuple, the return tuple, the six destructurings, the two arrays and the two array.get arguments.

**Effect on signals.** none: the mapped gaps, their bars and their order are the same.

**Effect on win rate.** none.

**Risk.** Compile: f_htfSlot calls a user function right after a request inside an `if`; both shapes exist in the last build that compiled, and the request stays out of loops. The request text moves about 1,300 lines down because it has to sit below f_htfProcess; nothing else reads the removed globals. No request call is added (six slot requests before and after, with two fewer series each). If any doubt remains, take the minimal variant.

### diet-3 · Four default-off cosmetic options removed whole (CE line, reversal triangles, frozen POC, prices in VP tabs)
- kind: diet · confidence: high · proxy delta: -515 · scope delta: -10 · verifier: unchecked

**Claim.** Four display options are off by default and nothing in the engine reads them, yet their inputs, tooltips, one UDT field, three drawing call sites and ten local scopes are compiled into every build.

**Evidence.** Line 90 `showCe = input.bool(false, "50% line", …)`: the Fvg.ce line is created only under `if showCe` (1591-1592) and guarded or deleted at 1585, 1599, 1602-1603, 1635, 2614-2617, 2663-2664, 2671-2672 (five `if` scopes). Line 85 `showReactTri = input.bool(false, "Reversal triangles", …)`: used only at 288 and 1426-1429 (a label.new and a while loop, two scopes), array at 1315. Line 151 `showFrozen = input.bool(false, "keep finished POC", …)`: only f_freezeDev (1054-1058: function, if, while) and its call at 1085, array at 1043. Line 154 `vpPrices = input.bool(false, "with prices", …)`: only `(vpPrices ? " " + f_price(L) : "")` at 2604, while each tab's hover already lists every level with its price (line 443 `tip := tip + array.get(edgeT, k) + "  " + f_price(array.get(edgeP, k)) + "\n"`). Measured: ce -198 / -5 scopes, triangles -151 / -2, frozen POC -120 / -3, prices -46 / 0; tokens -381, string chars -134; four input.bool calls, one label.new and two line.new call sites disappear (the project's rule: a built-in call counts all its arguments, defaults included).

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d3_off.py, four independent sub-edits (ce, tri, frozen, prices). ce: lines 89-90 → `showFvg      = input.bool(true, "Show FVGs", group = G4, tooltip = "Gaps end 4 bars past price; closed through = purple IFVG if in the idea, else frozen.")`; delete the field `line   ce` (485), `line.delete(old.ce)` (1585), the three lines `line ce = na` / `if showCe` / `ce := line.new(…)` (1590-1592), the `ce` argument of Fvg.new (1593: `Fvg.new(bx, ce, top, …` → `Fvg.new(bx, top, …`), `line.delete(f.ce)` (1599, 1635) and the four `if not na(f.ce)` blocks (1602-1603, 2614-2617, 2663-2664, 2671-2672). tri: lines 84-85 → `sweepMarkIn  = input.string("External only", "Mark sweeps", options = ["External only", "All", "Off"], group = G3, tooltip = "Circle at swept extreme (bigger for session levels); hidden in Value view.")`; delete lines 288, 1315 and 1426-1429. frozen: lines 150-151 → the vpDrawIn line ending `…, "All shown"], group = G6, tooltip = "Lines only; ticked profiles still feed context/confluence/targets. DEV POC strong neutral; rest Levels colour.")`; delete line 1043, f_freezeDev (1054-1058) and its call (1085). prices: lines 153-154 → `vpLabels   = input.bool(true, "Level labels", group = G6, tooltip = "A * after a DEV label = developing profile not yet eligible (see 'DEV eligible after').")`; in line 2604 delete ` + (vpPrices ? " " + f_price(L) : "")`. The tooltip sentences that describe other behaviour move word for word to the neighbouring input.

**Effect on signals.** none.

**Effect on win rate.** none.

**Risk.** Not invisible in Settings: four unticked options disappear. What the trader loses: the dotted 50 % line inside gap boxes (a plan's own zone outline, entry line and tab already mark the CE it trades), a triangle on the reaction candle (the Price Reaction row and the reaction alert stay), a faint POC line for finished sessions (OV / PD POC stay under 'Draw levels of'), prices inside VP tab text (the hover and the price scale show them). On default settings nothing on the chart changes; a user who had ticked one loses it. As far as I know TradingView keeps saved input values by input position, so after any build that adds or removes inputs the indicator should be reset to defaults (or removed and re-added) once; that holds for the whole round, not only for this cut. I could not confirm it from the docs on disk.

### diet-4 · Expressions and call shapes written out more than once, computed or emitted once
- kind: diet · confidence: high · proxy delta: -379 · scope delta: -1 · verifier: unchecked

**Claim.** The stop-fit test is computed twice per candidate with identical operands, the swept-side test five times per sweep, ten horizontal level lines repeat one line.new shape, `bar_index + 5` appears 21 times, and the internal-pivot scan and the CISD run copy their results through 16 and 10 extra statements.

**Evidence.** (a) Lines 2429-2431 `buf0 = math.max(slBufTicks * tick, math.max(slBufAtr * atr, slBufLegPct / 100 * nz(leg, 0)))`, `sl0 = d == 1 ? structStop - buf0 : structStop + buf0`, `noStruct = na(sl0) or (d == 1 ? sl0 >= entry - tick : …` and lines 2452-2454 `buf = …`, `sl = …`, `atrStop = …` are the same three expressions (87 tokens each); structStop, entry, leg and d are not written between them (2432-2451 only write st.vpModel, st.holdCount, st.pv* and model). (b) `(hiSweep ? sweepHiExt : sweepLoExt)` at 1347, 1350, 1356, 1381, 1382 and `(hiSweep ? intHiEq : intLoEq)` at 1356, 1381, 1382. (c) Lines 1292-1309: eight declarations, an `if`, an 8-tuple and eight copies around one f_pivScan() call. (d) Lines 1375-1379 and 1404-1408: `[cl, ch, cL, cn] = f_cisd(…)` plus four copies, twice. (e) `color.new(color.white, 100)` at 446, 1029, 1775, 2670, 2672, 2846. (f) `(st.swDir == 1 or st.swDir == -1)` 11 times, the bare form at 1462, 2638, 2800, the negated pair at 1067 and 1220; swDir only ever holds 0, 1, -1 or 2 (assignments at 1325, 1355, 1470-1477). (h) `bar_index + 5` 21 times. (i) Lines 747, 748, 756, 757, 2259, 2266, 2761, 2765, 2770, 2771 are all `line.new(x, y, <the +5 column>, y, color = …, style = …)`. Measured alone on the base file: a -87 (-1 scope), b -39, c -57 (-1 scope), d -41, e -22, f -54, i -61 (+1 scope), h -37; together -379 and -1 scope, all tokens; line.new call sites 15 → 6. /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/equiv_test.py checks b and f over every input combination.

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d4_dupes.py, independent sub-edits a b c d e f i h. (a) Above line 2427 declare once, with the unchanged text of 2452-2454, `buf = …`, `sl = d == 1 ? structStop - buf : structStop + buf`, `atrStop = na(sl) or …`; the refusal block becomes `if model != "" and not na(entry) and atrStop and not atrFallback and stopRefIn != "ATR Stop"` with its body dedented one level; lines 2429-2431 and 2452-2454 go; `if atrStop` / `sl := …` stay. (b) After line 1337 add `sideExt = hiSweep ? sweepHiExt : sweepLoExt` and `extMk = sideExt or (hiSweep ? intHiEq : intLoEq)`; lines 1347 and 1350 end in `not sideExt`; 1356 `st.swExternal := extMk or extendExt`; 1381 `if useSweepMk and (sweepMarkIn == "All" or extMk)`; delete 1382. (c) Line 873 `i = array.size(pivs) - 1` → `i = confirmed and useInternal ? array.size(pivs) - 1 : -1`; lines 1292-1309 → `[intHiSw, intLoSw, intHiLvl, intLoLvl, intHiEq, intLoEq, intHiPx, intLoPx] = f_pivScan()` (the function's own return order). (d) Move f_cisd (897-908) below the engine state, in front of the `Volume Profile engine` banner (line 917), and replace its last line `[lvl, hi, lo, k - 1]` by `st.cisdLvl := lvl`, `st.cisdRunHi := hi`, `st.cisdRunLo := lo`, `st.cisdBar := bar_index - (k - 1)`; the two call blocks become `f_cisd(newDir)` and `f_cisd(dx)`. (e) After line 303 `var int labelX = 6` add `noCol = color.new(color.white, 100)`; replace the six uses. (f) `(st.swDir == 1 or st.swDir == -1)` → `math.abs(st.swDir) == 1` (also the three bare forms); `st.swDir != 1 and st.swDir != -1` → `math.abs(st.swDir) != 1`. (h) After line 303 add `xEnd = bar_index + 5`; replace the 21 uses. (i) Above line 308 `clPosName = …` add `f_hl(int x, float y, color c, string sty) =>` with the body `line.new(x, y, xEnd, y, color = c, style = sty)`; the ten calls become e.g. `s.hiLn := f_hl(f_x(math.max(s.hiBar, bar_index - levelLookback)), s.hi, color.new(c, aUntaken), lst)` and `cisdLn := f_hl(f_x(st.cisdBar), st.cisdLvl, color.new(cc, 40), line.style_dotted)`.

**Effect on signals.** none.

**Effect on win rate.** none.

**Risk.** (a) sits in the candidate block other lenses are likely to edit (stop floor, buffers): apply it after them or drop it; the script names a non-matching anchor and with --lenient skips just that sub-edit. (d) makes f_cisd write st.* (field mutation of a global object, allowed) and so it must be defined below `var State st`. (c) makes the tuple the declaration of the eight globals; none is reassigned later. (i) adds one function scope. Otherwise each edit replaces an expression by the same expression.

### diet-5 · Constructor calls spell out what the type already provides (State.new, three Life.new, f_newSes, Piv.new, Profile.new)
- kind: diet · confidence: high for the proxy; medium for the compiled-size share · proxy delta: -438 · scope delta: -1 · verifier: unchecked

**Claim.** State.new lists 63 initialisers and Life.new is called three times with the same 19-argument list. 28 of them are `<bool> = false`, which is what a bool field is without them, and the 0 / "" literals can be the fields' own defaults, written once.

**Evidence.** Line 912 (248 tokens): `var State st = State.new(swDir = 0, swName = "", swExternal = false, reactOK = false, …, pvSlot = false)`: 13 `= false`, 24 `= 0`, 22 `= ""`, two `= -1`, two arrays. Lines 913-915 (89 tokens each): `var Life sh = Life.new(state = 0, dir = 0, tps = array.new<float>(), hit = 0, be = false, why = "", lastFvgBar = -1, …, ceHit = false)` three times. Lines 681-682: f_newSes only forwards five arguments and adds six `= false`. Line 847 `Piv.new(price = price, bar = bar, isHigh = isHigh, eq = false, eqLvl = price, eqN = 1)`. Line 919 `base = na`. Pine v6 type-system doc on disk: a field is `[field_type] <field_name>[ = <value>]`; 'If not specified, the field's default value is na, or false if the field's type is "bool"'; the default must be 'a literal value or a compatible built-in variable'. Objects doc: `pivotPoint.new(time, high)` is positional with the remaining fields defaulted. The last* fields are read and written through `sh` only (1880-1888, 2507, 2509); Ses.name is read only in `s.isPd ? "PDH" : s.name + " High"` (1278, 1283), never for the PD record. Measured: state -144, life -182, ses -88 (-1 scope), piv -12, profile -12; tokens -426.

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d5_ctor.py, sub-edits state, life, ses, piv, profile. state: in `type State` give every field that line 912 initialises with 0 or "" that literal as its default (46 fields, e.g. `int    swDir = 0`, `string swName = ""`), drop the 13 `= false` arguments; the call becomes `var State st = State.new(plTps = array.new<float>(), lnTps = array.new<line>(), ideaSes = -1, pvBar = -1)` (a `-1` is not a literal in the strict sense and stays in the call). life: same in `type Life` (state, dir, hit, why, lastFvgTf, nPlans, nWin, nLoss, nFull, nExp, confirmN), then `var Life sh = Life.new(tps = array.new<float>(), lastFvgBar = -1, lastVpBar = -1, lastBrkBar = -1, lastOteBar = -1)`, `var Life pl = Life.new(tps = array.new<float>())`, `var Life ct = Life.new(tps = array.new<float>())`. ses: delete f_newSes (681-682); lines 685-691 become `Ses.new("Asia", "ASIA", sAsiaCol, sAsiaOn),` … `Ses.new("NY Lunch", "LUNCH", sLunchCol, sLunchOn),` `Ses.new("", "PD", sPdCol, sPdOn, true))` (name, abbr, col, show, isPd are the type's first five fields; isPd = false is the default). piv: line 847 → `nw = Piv.new(price, bar, isHigh, false, price, 1)`. profile: in line 919 drop `base = na, `, `total = 0.0, ` and `, pocIdx = 0, pocVol = 0.0, bars = 0`, and give those four fields their literal default in `type Profile`. Safe core without field defaults (apply_diet.py --ctor-bools: -192 proxy, -1 scope): delete only the `= false` arguments, f_newSes and `base = na`.

**Effect on signals.** none.

**Effect on win rate.** none.

**Risk.** Compile: field defaults are a documented v6 feature this file has not used yet; the --ctor-bools fallback avoids them. Size model: the project's rule says a call counts all its arguments 'defaults included'; if that also holds for .new(), the compiled gain is smaller than the proxy's. The objects are field for field what they are today (pl and ct lose four `last* = -1` that only `sh` uses; the PD record loses a name nothing reads). Merge: a lens that adds a State field should give it a default in the type or add it to the slim call; the script tolerates extra arguments.

### diet-6 · Option and state strings compared again and again become one flag decided once
- kind: diet · confidence: high · proxy delta: -353 · scope delta: 0 · verifier: unchecked

**Claim.** The engine re-compares long option strings on every candidate: the IFVG close mode three times, the quality floor six, the VP kind five, the histogram side seven, the entry reference three. One bool or int decided at the settings (or one bool field) replaces them and takes 362 string characters out of live code.

**Evidence.** Line 277 `ifvgCloseMode = isPre ? "Pending at the IFVG (retest)" : isOrig ? "At the inversion close (original)" : ifvgCloseModeIn`, compared at 2369, 2405 (two identical `ifvgPend = model == "IFVG Close" and ifvgCloseMode == "Pending at the IFVG (retest)"` lines) and 2552. Line 262 `qualityFloor = isStrict ? "External sweep (VP-led ideas pass)" : isBal ? "External sweep or VP context" : isOrig ? "Off" : qualityFloorIn`, compared at 2217, 2237 (twice), 2472 (three times). st.vpKind (field 552) is written at 1064, 1210, 1215 and only ever compared with "Rotation": 1211 (`!=`), 1240, 2227, 2415, 2833. `vpPlace == "Left"` at 1027, 1028, 1111, 1112, 2716, 2717, 2718; `entryRefIn == "Confirmation Close"` at 2375, 2382, 2387; `gradeMode == "Confluence score"` at 2471 and 2827. Measured: ifvg -134, vprot -67, inputs -79, floor -75 (string chars -362, tokens +9). equiv_test.py (same directory as the script below) checks the floor code, the IFVG flag and the vpKind readers over every preset and option combination.

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d6_flags.py, sub-edits ifvg, vprot, inputs, floor. ifvg: line 277 → `ifvgPendMode  = isPre or (not isOrig and ifvgCloseModeIn == "Pending at the IFVG (retest)")`; delete the two `ifvgPend = …` lines (2369, 2405) and declare it once between lines 2365 and 2366 (after `usedFvg := f3`, before `if model != ""`, same indentation as that `if`): `ifvgPend = model == "IFVG Close" and ifvgPendMode` (the breaker and OTE blocks only run while model == "", so the value is the same at both old sites); line 2552 `… or ifvgCloseMode == "Pending at the IFVG (retest)"` → `… or ifvgPendMode`. vprot: field `string vpKind` → `bool   vpRot`; drop `vpKind = "", ` from State.new; 1064 `st.vpRot := false`; 1194 `newRot = false`; 1210 `newRot := (lvl == "VAL" and up) or (lvl == "VAH" and dn) or lvl == "POC"`; 1211 `… or st.vpModel != "" or not st.vpRot)`; 1215 `st.vpRot := newRot`; `st.vpKind == "Rotation"` → `st.vpRot` at 1240, 2227, 2415, 2833. inputs: after line 291 add `vpLeft = vpPlace == "Left"`, `erClose = entryRefIn == "Confirmation Close"`, `scoreOn = gradeMode == "Confluence score"`; replace the seven and three uses; delete the local `scoreOn = …` (2827); line 2471 starts `gradeNow = scoreOn ? …`. floor: line 262 → `qualityFloor  = isStrict ? 2 : isBal ? 1 : isOrig ? 0 : qualityFloorIn == "Off" ? 0 : qualityFloorIn == "External sweep or VP context" ? 1 : qualityFloorIn == "External sweep (VP-led ideas pass)" ? 2 : 3`; 2217 `qualityFloor != 0`; 2237 `floorPt = qualityFloor == 0 ? 0 : swPt ? 1 : vpPt and (qualityFloor == 1 or led == "VP-led") ? 1 : 0`; 2472 `floorOK = qualityFloor == 0 or (st.swDir == d and st.swExternal) or (qualityFloor == 1 and st.vpDir == d) or (qualityFloor == 2 and led == "VP-led")`.

**Effect on signals.** none.

**Effect on win rate.** none.

**Risk.** All four touch lines other lenses may edit (grading 2471, floor 2472, model selection 2366-2405). Each sub-edit is independent, and the vprot edit refuses to apply if vpKind is used in a way it does not cover. Readability: the quality floor becomes a 0-3 code (explained in a comment on the line). No visible text changes: the strings the trader reads in options, panel, tags and alerts stay.

### diet-7 · The scope lever: 49 local scopes freed by inlining single-use helpers, merging nested guards and folding mirrored if-pairs
- kind: diet · confidence: high for the count; medium-high for a clean first compile · proxy delta: -211 · scope delta: -49 · verifier: unchecked

**Claim.** The script stands at 521 of 550 local scopes by scopes.sh, 528 in the strategy build, and more if switch cases count. 27 small rewrites that keep every value give back 49 of them and 211 proxy units.

**Evidence.** Single-use helpers (definition line → only call): f_pos 305 → 309, f_markIdea 1779 → 1919, f_optConf 2207 → 2481, f_scoreGrade 2240 → 2471, f_roleStyle 2580 → 2602, f_roleDrawn 2583 → 2599, f_slotLtf 2680 → 2750, f_isPlanGap 2627 → 2644, f_devEligible 1152 → 1159, f_entryFromFvg 2071 → 2370, f_sesDraw 741 → 774, f_sesDrawDev 751 → 793, f_planBe 1946 → 2013; f_respectPass and f_trackClose (1694-1707) are each called once in the same loop (1711-1712). Nested guards: 1130-1131, 1175-1176, 1286-1289, 1451-1452, 2059-2062. Mirrored pairs: 2138-2147 and 2152-2156 (f_candidates), 2091-2094, 2170-2175 with 2188-2191 (the same sort twice), 1883-1888, 1077-1079, 1123-1125, 2591-2593, 2730-2739, 1846-1853, 2505-2509. Limitations doc on disk: 'The branches of a conditional expression using the ?: ternary operator do not count as local blocks.' The lazy `and` and `?:` these merges rely on (v6 migration guide: 'The and and or operators now evaluate conditions lazily') already guard na objects and empty arrays in the last build that compiled (3bb6285 lines 2237, 2268, 2568; here 2192 `if array.size(tps) > 0 and math.abs(array.get(tps, array.size(tps) - 1) - entry) < minLastR * R`, 2223 `zoneWin = not na(zoneF) ? ((zoneF.inKz or zoneF.inSb) …`, 2516). `d` is 1 or -1 in every function touched (called only from the candidate block, guard at line 2329). `f.lastTouch != bar_index` (1696) is always true: each gap lives in exactly one array and each array is passed once per confirmed bar. Per sub-edit, proxy / scopes: a1 -10/-1, a2 -10/-1, a3 -10/-1, a4 -12/-1, a5 -10/-1, a6 -10/-1, a7 -12/-1, a8 -16/-2, a9 -13/-3, a10 -9/-2, a11 -10/-1, a12 -10/-1, a13 -41/-3, a14 -7/-1, b1 0/-1, b2 0/-1, b3 0/-1, b4 +2/-1, b5 +3/-1, c1 -15/-5, c2 -6/-1, c3 -10/-4, c4 +1/-2, c5 -9/-3, c6 +7/-2, c7 +20/-5, c8 -5/-2. equiv_test.py (same directory as the script below) brute-forces c1, c2, c3, c7 and b5.

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d7_scopes.py, 27 independent sub-edits. A, inline: a9 lines 1152-1159 → `devEligible = not na(dev) and not na(dev.poc) and dev.bars >= f_devNeed()`; a8 line 2644 → `planGap = plLive and not na(st.plFvg) and st.plFvg.barIdx == f.barIdx and st.plFvg.tf == f.tf`; a10 line 2370 → `entry := model == "IFVG Close" and not ifvgPend ? close : entryRefIn == "50%" ? (usedFvg.top + usedFvg.bottom) / 2 : entryRefIn == "Far Edge" ? f_fvgFar(usedFvg, d) : entryRefIn == "Confirmation Close" ? close : f_fvgNear(usedFvg, d)` (the switch function goes); a4 line 2471 → `netPts = scoreNow - f_freePts(d, led)` then `gradeNow = gradeMode == "Confluence score" ? (netPts >= scoreAp ? "A+" : netPts >= scoreA ? "A" : "B") : f_grade(d, led, entry)`; a13 one function `f_gapPass(array<Fvg> arr, bool track)` whose loop body is `if track and f.state == 0` (the two min / max lines) followed by `if f.state != 2 and bar_index > f.barIdx + 1`, `zd = f.state == 1 ? -f.dir : f.dir`, `f.resp += (zd == 1 ? (…) : (…)) ? 1 : 0`, called as `f_gapPass(f_slotArr(k), k <= 2)`; the Fvg.lastTouch field, its `-1` in Fvg.new and the noFvg stand-in array go; the other a-edits paste the helper's one expression or block at its only call. B, merge: b2 lines 1175-1176 → `if not na(p) and not na(p.poc)`; b5 → `if wantClose and f.invBar == bar_index` / `else if not wantClose and f.invBar < bar_index`. C, fold: c1 lines 2138-2142 → `if s.done and (d == 1 ? not s.hiTaken and s.hi > entry : not s.loTaken and s.lo < entry)` with `array.push(pool, d == 1 ? s.hi : s.lo)` (pivots and FVG edges alike); c3 → `array.sort(poolA, d == 1 ? order.ascending : order.descending)` (array.sort's order parameter is 'series sort_order'); c4 → `sh.lastFvgBar := na(f) ? -1 : f.barIdx` and `sh.lastFvgTf := na(f) ? "" : f.tf`; c5 → `devKind = na(dev) ? "" : dev.kind`. c7 (stats counters as `x += cond ? 1 : 0`, the style of lines 2017-2018) and c8 (dupShadow as one ternary) sit in code the evidence and slot lenses are likely to rewrite: optional; `--skip 7.c7,7.c8` still frees 42.

**Effect on signals.** none.

**Effect on win rate.** none (the stats counters in c7 are equivalence-checked; nothing is relabelled).

**Risk.** Many small edits and no compiler: each is mechanical and switchable, but a typo in any one is a compile error, so apply the script rather than retyping. The lazy-evaluation guards are the pattern the compiled build already depends on. a11, a12 and a14 paste blocks into f_sesCommit, f_sesUpdate and the lifecycle loop; the enclosing if / else chains are statements whose value is not used. scopes.sh counts neither one-line functions nor switch cases; a10 also removes four switch cases if TradingView counts those.

### diet-8 · State that is written and never read, an unused parameter, two aliases, one dead write
- kind: diet · confidence: high · proxy delta: -75 · scope delta: 0 · verifier: unchecked

**Claim.** Four fields are only ever written, one function parameter is never used, two globals rename another global for a single use, and one string is stored that nothing displays.

**Evidence.** Life.buf (677) and State.plBuf (621): written at 1866, 1978, 2530 and never read (f_lifeStep, 1784-1843, has no L.buf); the last parameter of f_shStart, `float buf` (1857), only feeds it. State.nCtrl (626): only `st.nCtrl += 1` (1906); the stats row divides by nCtrlWin + nCtrlLoss (2850). State.pvTpN (636): written at 2444 and 2494, never read. Profile.done (518): written at 1082, 1139 and in f_newProfile (919), never read (every `.done` read is on a Ses: 812, 2111, 2138, 2317, 2735, 2791). f_fvgAdd's parameter `bool isHtf` (1576) is not used in its body (call sites 1647, 1677). `fvgTxtSz = lblSzUp` and `markSize = lblSz` (296-297) are used once each (1589, 1775). `st.swName := "Two-sided"` (1326) is never shown: the row prints its own text while swDir == 2 (2835), and every later one-sided sweep rewrites the name (1357; extendExt needs st.swDir == newDir, which a two-sided state never is). Measured: buf -18, nctrl -10, pvtpn -15, profdone -12, ishtf -7, alias -6, twosided -11.

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d8_dead.py, sub-edits buf, nctrl, pvtpn, profdone, ishtf, alias, twosided. buf: delete the fields Life.buf and State.plBuf, the lines `pl.buf := st.plBuf` (1978), `st.plBuf := buf` (2530), `sh.buf := buf` (1866), the parameter `, float buf` of f_shStart and the argument `, buf` at 2512. nctrl: delete the field (its comment moves to nCtrlWin), `nCtrl = 0, ` in State.new and `st.nCtrl += 1` (1906). pvtpn: delete the field, `pvTpN = 0, ` in State.new, `st.pvTpN := 0` (2444) and `st.pvTpN := array.size(tps)` (2494). profdone: delete `bool   done` in type Profile, `done = false, ` in f_newProfile, `dev.done := true` (1082) and `wk.done := true` (1139). ishtf: `string tfLbl, bool isHtf, int cap` → `string tfLbl, int cap` and drop the argument at the two calls (1647 `chartTfLabel, false, maxFvg` → `chartTfLabel, maxFvg`; 1677 `f_tfLabel(tf), true, maxHtf` → `f_tfLabel(tf), maxHtf`). alias: delete lines 296-297; 1589 `text_size = lblSzUp`; 1775 `size = lblSz`. twosided: delete line 1326. The script copes with diet-5 having been applied first.

**Effect on signals.** none.

**Effect on win rate.** none.

**Risk.** Compile risk very low: each edit asserts that the removed name no longer occurs. Size-model caveat: the limitations doc says 'the compilation process omits any unused variables, functions, types, etc. from the final IL form', so part of this may already be free in the compiled form; the proxy gain is certain, the real one may be near zero. Merge: if another lens starts reading one of these fields (the evidence lens may use nCtrl), the script refuses that sub-edit.

### diet-9 · Reserve, not behaviour-free: three default-off or legacy options removed whole (second SMT market, Right Side gap placement, ATR fallback stop)
- kind: diet · confidence: high that it is inert on defaults; medium on whether it is wanted · proxy delta: -1129 · scope delta: -9 · verifier: unchecked

**Claim.** If the round needs more than diet-1…8 give, three options that are inert on the default settings carry eight inputs, a request call site, eleven scopes' worth of branches and about 1,130 proxy units. Removing them changes nothing on the trader's chart but takes the options away.

**Evidence.** smtOn2 (line 129) defaults to false: d2 (1526, 1543) is then always false, and the second feed (402), its ta.highest / ta.lowest series (408-409) and c2 are carried for nothing. htfPlace (121) defaults to "Price Action": Fvg.rightSide is false for every gap and f_placeRight (2606-2617) never moves a box; with the three-column layout (lines end at +5, histogram from +6, label column behind it; README 'Layout') a box parked at +3…+15 would be painted over anyway. atrFallback (185) defaults to false and stopRefIn to the structure ladder: line 2432 `if noStruct and not atrFallback and stopRefIn != "ATR Stop"` then refuses every candidate whose stop does not fit, so `atrStop` (2454) is false for every candidate that reaches it and lines 2455-2456 and 2468-2469 never run; README 'Why the stop was hit so often', item 3, names the fallback as a cause of stop-outs. Measured on top of diet-2…8: smt2 -259, right -408 / -7 scopes, atr -462 / -2 scopes = -1,129 / -9; alone on the base file -1,205 / -10 (tokens -595, string chars -610).

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d9_reserve.py (apply_diet.py --reserve), sub-edits smt2, right, atr; written to apply to the base file or after diet-2…8, before the const pass. smt2: delete lines 129-130 (smtOn2, smtSym2), 402, 408-409, the two `var float prevP?C2 = na` (1498, 1502), the c2 and d2 lines and `prevP?C2 := c2` in both halves; 1519 `if confirmed and smtOn1`; `if d1 or d2` → `if d1`; `st.smtWho := f_symShort(smtSym1)`. right: delete lines 121-123 (htfPlace, htfOffset, htfWidth), the field Fvg.rightSide with its parameter and arguments (1576, 1593, 1647, 1669, 1677), f_placeRight (2606-2617) and its call (2741-2742); f_fvgFreeze keeps only `box.set_right(f.bx, bar_index)` (plus the CE line if diet-3 was not applied); in f_gapVis the body of `if not f.rightSide` (2660-2664) is dedented. atr: delete lines 185-186 and 203 (atrFallback, slAtrMult, atrMinTp1R), the option "ATR Stop" (178) and its switch case (2411); 2432 becomes `if noStruct`; delete 2454-2456 and 2468-2469; the tooltip at 188 becomes "Structural stop beyond the first value skips the idea; targets beyond the second are ignored."

**Effect on signals.** none on the default settings. One caution: if the funnel or lifecycle lens proposes to revive the ATR fallback to rescue 'no structural stop' ideas, drop the atr sub-edit.

**Effect on win rate.** none on the default settings.

**Risk.** A feature removal, not a refactor: the trader loses the option of a second SMT market (YM), of parking 15m+ gaps right of price, and of an ATR stop when no structure fits. README lines 40, 79, 101, 113 and 114 mention them and need a touch. Eight inputs disappear, so the saved-settings caution of diet-3 applies. Take it only if the round needs the room, and one sub-edit at a time.

### diet-10 · Reserve: tooltips that repeat their own title (-366), or all fifteen Custom-only tooltips (-1,653)
- kind: diet · confidence: high · proxy delta: -366 · scope delta: 0 · verifier: unchecked

**Claim.** Tooltips are 9,586 of the file's 21,241 string characters and were already condensed to 110. Nine of them mostly restate the input's own title or option labels and can lose that half with every other fact kept; the larger lever is to drop the tooltips of the fifteen inputs that the presets overwrite.

**Evidence.** Variant a, examples: line 200, titles "No ideas in the first (min) of a session" and "and (bars) after a two-sided sweep", tooltip "No plan/alert this many minutes after a ② session opens, or this many bars after a two-sided sweep. 0 = off." (108 chars, of which only '② session' and '0 = off' are new information). Line 209, options "Pending at the IFVG (retest)" / "At the inversion close (original)", tooltip "Pending (default): plan armed at the IFVG, waits for retest. At the close: enters at the inversion close." (105). Variant b: lines 254-277 overwrite legMinAtrIn, oneIdeaPerSweepIn, qualityFloorIn, htfBiasIn, coolStopIn, openQuietMinIn / reviewQuietIn, ifvgCloseModeIn, ceDowngradeIn, trendLockIn, apExtraIn, needOptIn, noFullFillIn, tradeWindowIn, mocQuietIn, replacePendingIn under Balanced, Strict and Original (e.g. line 263 `htfBias = isPre ? "Value location (OV / PD)" : isOrig ? "Off" : htfBiasIn`), so on the trader's preset those fifteen tooltips (1,608 chars) describe inputs that do nothing. Measured: a -366, b -1,653 (not additive: b contains seven of a's nine).

**Proposed change.** Script /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/d10_tips.py (apply_diet.py --tips a or --tips b). Variant a, old → new tooltip text: line 200 → "② session opens; 0 = off."; line 209 → tooltip argument deleted; line 226 "Lunch: midday VA cross not recorded (re-confirm after 13:30). Replace: higher score replaces a pending plan." → "Lunch crosses must re-confirm after 13:30. Stronger = higher score."; line 198 "After a stop-out no same-direction idea from that sweep / VP cross until a new sweep, cross or opposite idea." → "Same direction only; lifts on a new sweep, VP cross or opposite idea."; line 94 "Max stored gaps; beyond this the oldest (dead first) are dropped. Lower = quieter chart." → "Beyond this the oldest (dead first) are dropped. Lower = quieter chart."; line 158 "Developing histogram on 1m charts too; untick if it hides price action." → "The developing histogram; untick if it hides price action."; line 162 "'VP Hold' fires only while the confirming close is within this distance of the crossed level (no chasing)." → "Fires only while the confirming close is this near the crossed level (no chasing)."; line 218 "On: saved only if sweep / entry touched a mapped 15m+ FVG in the trade direction or a fresh SMT agrees." → "Sweep / entry touched a mapped 15m+ FVG in the trade direction, or a fresh SMT agrees."; line 83 "Leg = sweep extreme to farthest print since. No FVG/IFVG entry until the leg is ≥ this × ATR(14). 0 = off." → "Leg = sweep extreme to farthest print since; no FVG/IFVG entry below this. 0 = off." Variant b: delete the `, tooltip = "…"` argument on lines 83, 184, 196, 197, 198, 200, 209, 212, 213, 217, 218, 219, 220, 224, 226 and keep the text in README 'Engine rules'.

**Effect on signals.** none.

**Effect on win rate.** none.

**Risk.** No engine or compile risk (strings only). Variant a loses nothing a title does not already say. Variant b removes the in-app help for a user who switches to the Custom preset; it is a documentation trade, to be taken only if the round is short of room. Several tooltips are also stale (see notes); if the defects lens rewrites them, apply this after it.

**Auditor notes.** TOTALS (measured on private copies of r7/base.pine with scratchpad/proxy.py and r7/scopes.sh). diet-1…8 together: proxy 47,519 → 43,716 (-3,803; tokens 26,278 → 24,792, string chars 21,241 → 18,924), scopes 521 → 459 (-62). With the conservative variants (--htf-min --ctor-bools): -3,251 / -61. Without the const pass (diet-1): -2,395. Adding the reserve and tooltip variant a: 42,234 / 450; with tooltip variant b: 40,947 / 450. The proxyDelta of each finding is its increment in the canonical order, so diet-1…8 sum to -3,803; alone on the base file diet-1 is -1,730, diet-4 -384, diet-6 -355, diet-7 -192, diet-8 -79.

HOW TO APPLY. /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/diet/apply_diet.py <in.pine> <out.pine> [--only 1,2,…] [--skip 7.c7,4.a] [--reserve] [--tips a|b] [--htf-min] [--ctor-bools] [--lenient] applies the patches to a copy and prints the per-finding deltas (it refuses to write inside the repository). Every edit is an exact anchor with an asserted occurrence count. diet-2…8 commute: 110 random orders gave one identical file, 0 failures (commute_test.py in the same directory); diet-9 and diet-10 run after them, diet-1 last. Ready-made results in that directory: final_core.pine (diet-1…8), final_all.pine (plus reserve and tips a), final_max.pine (plus tips b), alone_diet-N*.pine (each finding alone).

CHECKS RUN ON EVERY OUTPUT (no compiler exists here): scratchpad/scan.py shows only the known false positives; lint.py in the same directory (bracket balance, block headers with a body, user-function call arity, positional constructor arity, field names) is clean; equiv_test.py brute-forces the boolean rewrites; the indicator() line is untouched, so gen_strategy.py's assert still holds, and every identifier the strategy tail reads still exists. The repository file is byte-identical to base.pine; I ran no git command, but I did read the text file /home/user/claude-code/.git/logs/HEAD once to put the builds in scratchpad/hist in commit order.

ROBUSTNESS AGAINST THE OTHER LENSES. With --lenient a sub-edit whose anchor no longer matches is skipped and named, the rest applies. Tried on the other auditors' current drafts under r7/funnel, lifecycle, scoring, decision, evidence and slot: 0 to 4 sub-edits skipped, -3,542 to -3,828 proxy and -55 to -62 scopes kept, lint clean each time. The overlaps are where expected: stop fit (4.a), sweep block and pivot scan (4.b-d), stats counters (7.c7), dupShadow (7.c8), Life.new / nCtrl when a lens changes them.

WHAT IS PROVEN HEADROOM AND WHAT IS ONLY PROXY. Nobody can inspect the compiled form; the project rule (string literals by length, calls with all arguments) rests on one data point: the build that failed at 100,889 measures 64,085 on the proxy. Robust under any size model: diet-2 (12 fewer requested series, 54 globals, 9 arrays), diet-3 (4 inputs, 3 drawing calls), diet-4 (duplicate expressions, 9 line.new call sites), diet-6 (362 chars of live string comparisons), diet-7, diet-10. Model-dependent: diet-1 (neutral if the compiler folds constants back into each use; it cannot get worse), diet-5 (smaller if .new() is counted with all fields regardless), diet-8 (the limitations doc says unused code is already omitted from the compiled form). On the token axis the base file has 26,278 tokens against 27,018 in the last build known to compile, so only 740 tokens of proven room; +1,500 of new logic without token cuts would leave known territory, and diet-2…8 free 1,486 tokens.

SCOPE COUNT CAVEATS. The strategy build carries 7 more scopes than the indicator (528 today, 466 after diet-1…8), so the real ceiling for the round is the strategy file. scopes.sh does not count switch cases (10 in two switches) or one-line functions; if TradingView counts each case as a local block the true figure is about 531 today. diet-7 a10 removes four cases, the reserve one.

NOT PROPOSED, WITH REASONS. One request.security in a for…in loop over the six slot timeframes is documented as legal with dynamic requests and would remove five more call sites, but it turns the request into a series-timeframe request inside a loop, which cannot be proven on paper. The plan state is mirrored between st.pl* and the Life object pl (27 copies per bar, lines 1966-2004); removing the mirror touches about 150 references. The mirrored SMT and session hi / lo blocks only fold with history operators on function parameters (pitfall 10). For scale: the 184 inputs are 17,946 proxy units (38 % of the file), the ⑨ group's 35 inputs 4,493; removing the Custom preset would be the largest single lever and is not recommended, because every later tuning round needs those inputs.

FOR NEIGHBOURING LENSES, one line each. Defects: tooltips at lines 68 (8 bars right), 90 (4 bars past price), 168 (113 chars, '2/VP session'), 171 ('up to 10 points', the panel shows /11), 176 (17 bars past price), 177 ('Near Edge … (default)', the default is 50%), 188 (falls back to the ATR stop) and 222 (ideas only inside the killzones) no longer describe the code. Decision: the group title '⑨ Selectivity (Custom preset only)' is wrong for eleven inputs the engine reads under every preset (zoneMaxAge, minTradeGapAtr, cisdMaxRun, mssLook, confirmDistAtr, confirmFill, kzAm, kzPm, lateWin, sbAm, sbPm), plus resweepAtr under Strict.

---

## Lens: defects (6 findings, not verified)

### defects-1 · Save -> 'Expired · target first' -> re-arm loop: the slot give-back removed the only brake (one setup, an alert every two bars)
- kind: defect · confidence: high · proxy delta: -56 · scope delta: -1 · verifier: unchecked

**Claim.** A pending plan armed on the gap's confirming candle usually takes the leg extreme as TP1. The next new high expires it ('target first'), f_planEnd releases the gap and, since round 6, hands the session slot back, so the same gap is re-saved two bars later with a new alert, a new ○ tag and nPlans / nExp +1, for as long as the leg extends. Before round 6 the cap stopped this after two saves (the starvation README #2 describes); now nothing does.

**Evidence.** f_lifeStep 1805-1807: `else if n > 0 and (d == 1 ? high >= array.get(L.tps, 0) : low <= array.get(L.tps, 0))` / `endState := 5` / `result := "Expired · target first"`. f_candidates 2149-2150 pushes the leg extreme (`array.push(pool, st.legExt)`). f_planEnd 1916-1917 (round 6): `if state == 6 or (state == 5 and str.startswith(result, "Expired"))` -> `st.ideaCount := math.max(0, st.ideaCount - 1)`; 1943-1944 `st.plFvg.used := false` for every expiry except 'stop swept' / 'full fill'. Save block 2544 `st.nPlans += 1`, 2557 `newPlan := true`, alert at 2913. Trace, NQ 1m, ATR 10, London low swept to 19,996: S+2 leaves the gap 20,010-20,024 (CE 20,017, SL 19,993.5, R 23.5), leg high 20,046 = TP1 -> saved, alert 1. S+3 high 20,052 -> expired, ○ tag, nExp 1, slot back, gap released; the candidate evaluated on that bar stores 'same bar as the last result' (2499), so the Decision row reads NO, and a shadow is started that itself expires one bar later (Filtered +1). S+4: same gap, same entry and stop, TP1 20,058 -> alert 2. S+5 high 20,061 -> expired again, and so on up to the 40-bar zone age. Panel: GO / NO / GO / NO, 'Saved · 5 ideas · exp 4' for one setup.

**Proposed change.** Delete lines 1805-1807 of f_lifeStep (the `else if n > 0 and (d == 1 ? high >= array.get(L.tps, 0) : low <= array.get(L.tps, 0))` arm and its two assignments). The chain then reads `if bar_index - L.bar > pendingBars ... else if (d == 1 ? low <= L.sl : high >= L.sl) ...`; `n` is still used by the active branch. A pending plan then ends only by time, stop swept, zone failed, deeper sweep or replacement; plan and shadow follow the same rule. Update the README sentence 'a pending plan expires if TP1 prints before the fill'. Funnel, lifecycle and slot propose richer variants of this repair: apply one, not several.

**Effect on signals.** Alerts and the Saved count fall to the real number (at most 2 per zone, from up to one per two bars); no real fill is lost, because the plan is no longer dead on the alternate bars. Tradable signals: unchanged to slightly up.

**Effect on win rate.** None on decided ideas (expiries are not counted). Slightly up on fills that follow an extension, since TP1 stays the level chosen at arming instead of moving to each new leg high. 'exp', ○ tags and the Filtered count stop inflating.

**Risk.** Reverses a documented rule. A pending plan can sit below price for up to 20 bars and holds the slot (a stronger setup at an equal or better entry can still replace it). TP1 may have printed once before the fill; hitting it again after the fill is still a real exit. No compile risk: an else-if arm is removed, the function's last statement is unchanged.

### defects-2 · A pending plan counts the arming bar's own range as its touch: IFVG Close never waits for the retest, and the fill is booked at a price nobody could get
- kind: measure · confidence: high · proxy delta: -15 · scope delta: 0 · verifier: unchecked

**Claim.** At save, st.plTouched is set from the save bar's low / high. The next close beyond the zone then activates the plan at the CE price although price never traded there after the alert. Shadows start with touched = false, so Saved and Filtered are not measured by the same rule, and Saved carries fills a trader cannot realize.

**Evidence.** Save block 2531: `st.plTouched := not liveNow and (d == 1 ? low <= entry : high >= entry)`; shadow start 1867: `sh.touched := false`. f_lifeStep 1791 keeps the flag sticky; 1814-1819 activate on `L.touched and held`, with held = close beyond max(entry + 0.1 x atrRisk, zone edge) (1792). For IFVG Close (2369-2375: `ifvgPend`, entry = CE, liveNow false) the inversion candle has almost always traded through the CE, so the flag is true at save. Example, NQ 1m, ATR 10: bearish gap 20,010-20,018 (CE 20,014), wick 19,996, SL 19,993.5, R 20.5, TP1 20,027. Inversion bar N: low 20,006, close 20,025 -> saved 'Pending', plTouched true. Bar N+1: low 20,020, close 20,024 > 20,018 -> ACTIVE at 'entry 20,014', a price not traded since the alert. From 20,024 the driftless chance of 20,027 before 19,993.5 is 30.5 / 33.5 = 91 %; from a real fill at 20,014 it is 20.5 / 33.5 = 61 %. README: the inversion 'arms a pending plan at the IFVG itself ... and waits for price to come back'; retest plans act 'like a resting limit order'. Round 6 widened it: arming needs only `beyond >= 0` (2049, 2066), so a bar that wicks to the CE and closes on the zone edge now arms with its touch already counted. The line is unchanged from the compiled build.

**Proposed change.** Line 2531: `            st.plTouched := not liveNow and (d == 1 ? low <= entry : high >= entry)` -> `            st.plTouched := false` (the shadow's rule at 1867). If the round instead adopts the lifecycle lens's 'book the fill at the confirming close' model, the line may stay, but then the README's IFVG paragraph must change. Do not copy the arming-bar touch into f_shStart (the evidence lens's parity option) unless the booked price is fixed too.

**Effect on signals.** None on saved ideas or alerts. Fewer activations where the only touch was the arming bar (most IFVG Close plans, retests armed late): they now need a real retest; the slot comes back if they expire.

**Effect on win rate.** The displayed Saved win % loses fills worth roughly +15 to +30 points of TP1 probability each, so it may print lower; what it prints can then be traded with a limit at the alert price, and Saved vs Filtered becomes a like-for-like comparison.

**Risk.** Lower activation count may look like fewer signals. Magnitude is unmeasured: it depends on the share of IFVG Close and late-armed plans. No compile risk (bool literal into a bool field).

### defects-3 · Gap-form displacement confirms the reaction while price is still beyond the swept level; the level-loss rule ends the idea on that same bar
- kind: signals · confidence: medium · proxy delta: 27 · scope delta: 0 · verifier: unchecked

**Claim.** Round 6 lets any ④-sized FVG confirm the reaction. In a raid that closes back beyond the level before reversing, the first small gap off the low sets reactOK while the close is still on the wrong side, and the 'close back through the swept level' rule, which only fires once reactOK is true, ends the sweep on that bar. The compiled build kept waiting for a real displacement; this build loses the reversal.

**Evidence.** Step 4, 1415: `... or ((d == 1 ? low - high[2] : low[2] - high) >= math.max(minFvgPts, minFvgAtr * atr) and (not midClose or ...))`, then 1419-1420 `if isDisp or (isSharp and fresh)` -> `st.reactOK := true`. Same bar, 1476-1477: `else if st.reactOK and not na(st.swLevel) and (st.swDir == 1 ? close < st.swLevel : close > st.swLevel)` -> `st.swDir := 0`. While reactOK is false, closes beyond the level only re-base (1390-1409). Trace, NQ 1m, ATR 10, London low 20,000: bar 1 low 19,996, close 20,003 (sweep). Bars 2-3 close 19,993 and 19,986, low 19,984 (re-bases). Bar 4 high 19,991. Bar 5 close 19,997. Bar 6 low 19,994, close 19,998.5: gap 19,991-19,994 = 3 pts >= 0.25 ATR -> reactOK -> close < 20,000 -> idea ended. Bar 7 closes 20,008 with no context, and the level is already taken, so it cannot be swept again. README #4 intended the opposite ('confirmed nothing and the sweep timed out').

**Proposed change.** Line 1419: `        if isDisp or (isSharp and fresh)` -> `        if (isDisp or (isSharp and fresh)) and (st.swDir != d or na(st.swLevel) or (d == 1 ? close >= st.swLevel : close <= st.swLevel))`. A reaction is confirmed only once the close is back on the trade side of the swept level; the sweep bar itself always is, and VP-context reactions are untouched. The funnel lens proposes a wider level-loss rewrite: apply one of the two.

**Effect on signals.** Up: deep-raid V reversals at session levels survive until the candle that reclaims the level. Rough guess 10-20 % of external sweeps close back beyond the level before reversing.

**Effect on win rate.** Neutral to slightly up: these are the method's core stop-hunt reversals, and every later gate still applies.

**Risk.** A displacement printed beyond the level is ignored, so confirmation waits for the next qualifying candle or gap after the reclaim (1-3 bars later, or the 30-bar timeout as before round 6). Frequency is an estimate. Compile: one condition, same types as line 1477.

### defects-4 · README #6 not met: the re-based sweep is still 'cooled' whenever a same-direction VP cross is alive
- kind: signals · confidence: high · proxy delta: 7 · scope delta: 0 · verifier: unchecked

**Claim.** Round 6 waives only the sweep clause of the cooldown on the stop bar. The second clause, the VP cross recorded at the stop-out, still matches after a price-action stop-out, so the second-sweep re-entry the round set out to allow is refused as 'NO · cooldown after a stop-out' until the cross ages out.

**Evidence.** f_planEnd 1924-1926: `st.coolDir := st.plDir` / `st.coolSwBar := nz(st.rebaseBar, -1) == bar_index ? -1 : st.swBar` / `st.coolVpBar := st.vpBar`. Line 2322: `cooled = coolStop and dirNow == nz(st.coolDir) and ((st.swDir == dirNow and st.swBar == nz(st.coolSwBar, -1)) or (st.vpDir == dirNow and st.vpBar == nz(st.coolVpBar, -1)))`. f_vpReset() runs only for VP-led plans (1938-1939), so the cross survives a price-action stop-out. Trace: bullish OV VAL cross at bar 100 (vpDir 1, vpBar 100); FVG Retest long saved 110, active 113; bar 125 wicks through the stop below the sweep low and closes back. The sweep re-bases (swBar 125, coolSwBar -1), but coolVpBar = 100 = vpBar and vpDir = 1 -> cooled -> saveSlot false. The re-entry built on bars 126-135 is refused until bar 160 (`VP context valid for` 60) or a close 1 ATR back through the level. The input's tooltip promises 'until a new sweep, cross or opposite idea'. VP alignment is a common point of A-grade ideas under Balanced.

**Proposed change.** Line 1926: `            st.coolVpBar := st.vpBar` -> `            st.coolVpBar := st.swDir == st.plDir ? -1 : st.vpBar`. The cross is cooled only when the stopped idea had no sweep of its own. This is the same edit as the funnel lens's 'cooldown VP clause': apply once.

**Effect on signals.** Up: the second-sweep re-entry is no longer blocked when a same-direction cross up to 60 bars old is alive, perhaps a third of stop-outs through the wick.

**Effect on win rate.** Unknown to neutral. The re-entry needs a fresh displacement, shift and zone; judge it on the Saved row.

**Risk.** After a price-action stop-out, VP Hold / VP Retest ideas from the same cross are no longer cooled (hold progress is still reset at 1941). No compile risk (int ternary into an int field).

### defects-5 · Decision row replays a stale slot refusal
- kind: ux · confidence: high · proxy delta: -1 · scope delta: 0 · verifier: unchecked

**Claim.** The round-6 pvSlot test hides a slot refusal only while the save slot is open. During a cooldown or a quiet period the row keeps showing 'NO · a plan is already active' with no plan on the chart, and 'weaker than the pending plan' is not classed as a slot refusal at all, so it outlives the pending plan and is drawn as a dotted 'not saved' idea.

**Evidence.** 2492 `st.pvSlot := not saveSlot`. 2499 picks 'weaker than the pending plan' only when saveSlot is true, so pvSlot is false for it. 2852: `pvFresh and st.pvBlock != "" and st.pvDir == dirNow and not (st.pvSlot and saveSlot) ? "NO · " + st.pvBlock`. Case a: a candidate evaluated while a plan was active stores 'a plan is already active'. The plan is stopped, the cooldown keeps saveSlot false, no new candidate is evaluated (its gap is spent): the row reads 'NO · a plan is already active' for up to `Show result for` (30) bars and hides the `cooled ? "NO · cooldown after a stop-out"` arm further down the same chain. Case b: 'NO · weaker than the pending plan' stays up to 30 bars after that plan has gone, and 2768 draws it as '<grade> · <model> · not saved'.

**Proposed change.** Line 2852, inside decTxt: `and st.pvDir == dirNow and not (st.pvSlot and saveSlot) ? "NO · " + st.pvBlock` -> `and st.pvDir == dirNow and not st.pvSlot ? "NO · " + st.pvBlock` (a slot refusal falls through to the live chain, which already names cooldown, window and quiet period). Line 2492: `        st.pvSlot := not saveSlot` -> `        st.pvSlot := not saveSlot or not replaceOK` (replaceOK is declared at 2484). The decision lens rewrites this row: merge with it.

**Effect on signals.** none

**Effect on win rate.** none

**Risk.** On the bar a plan ends, the row shows the live WAIT text instead of 'same bar as the last result'. No compile risk.

### defects-6 · Three small text and edge defects in round-6 lines
- kind: defect · confidence: high · proxy delta: 8 · scope delta: 0 · verifier: unchecked

**Claim.** The gap-form displacement test omits the detector's 'gap > 0' and so accepts a zero gap when both ④ minimums are 0. The preset tooltip still says '2/VP session' and is 113 characters, over the project's 110 limit. The no-stop refusal says 'within 4 ATR' when the stop was in fact too tight.

**Evidence.** a) 1415 `(d == 1 ? low - high[2] : low[2] - high) >= math.max(minFvgPts, minFvgAtr * atr)` versus the detector at 1643 `bullGap > 0 and bullGap >= minGap`. With 'Min size · points' 0 and 'ATR ×' 0, two candles that merely touch (low == high[2]) count as a displacement although no FVG is stored. b) Line 168 tooltip: 'Balanced (default): A, any hour, 1.5 ATR leg, 2/VP session; Strict: killzones, bias, 2 ATR; Original: B, no gates'; the bucket is the ② session since capKey at 2475. c) 2431 sets noStruct when `math.abs(entry - sl0) < 0.5 * atr`, but 2449 always prints `"no structural stop within " + str.tostring(maxSlAtr) + " ATR"`. Example: gap 0.5-4 above the wick, CE 2.25, stop -2.5, risk 4.75 < 5 -> 'NO · no structural stop within 4 ATR'.

**Proposed change.** a) Line 1415: `>= math.max(minFvgPts, minFvgAtr * atr) and (not midClose` -> `>= math.max(minFvgPts, minFvgAtr * atr, tick) and (not midClose` (`tick` is declared at 323). b) Line 168 tooltip -> "Balanced (default): A, any hour, 1.5 ATR leg, 2/session; Strict: killzones, bias, 2 ATR; Original: B, no gates" (110 characters). c) Line 2449: `"no structural stop within " + str.tostring(maxSlAtr) + " ATR"` -> `"no structural stop between 0.5 and " + str.tostring(maxSlAtr) + " ATR"`.

**Effect on signals.** none (a only matters when both minimums are set to 0)

**Effect on win rate.** none

**Risk.** The refusal text also feeds the shadow tag hover (one wording, by design). math.max with three arguments is valid. No scope change.

**Auditor notes.** COMPILE AND RUNTIME: no error found. round6.diff is exactly the delta between the last compiled build (scratchpad/hist/3bb6285.pine, proxy 49,909) and the current file, so the audit covered every hunk of it. Mechanical checks, all clean apart from known false positives (hex colours, tuple returns, input overloads): scope-aware visibility of every identifier, including 'a global must sit above the function that reads it'; no duplicate declaration and no shadowing; all 93 user-function call arities; every object field against its type (all 108 State fields used, no removed field referenced); the named fields of each Type.new; a recursive-descent syntax parse of all 2,587 statements; block structure (no empty block, no else without if); no function reassigns a global; the final-statement shape of every function is identical to the compiled build (no CE10235 exposure); built-in names and named arguments against a signature table read as data. Zero references remain to any identifier the round removed. `var int labelX` is legal: it is assigned at global scope inside the heavyDraw block and only read in f_edgeFlush, as fvgSes and dev already are; f_histW returns int, so `hw + 7` is int. No new na-object or index access. Strategy file is in sync with the indicator (re-derived in memory, byte-identical; 528 scopes). Only watch-point at first compile: line 2852 is now the longest expression (1,202 characters, 15 ternaries; the compiled build had 990 characters and a 15-ternary line).

TRACED AND DOING WHAT THE README SAYS: stop ladder (wick 0, gap 3-9: CE 6, SL -2.5, R 8.5 accepted; gap 0.5-4: risk 4.75 < 0.5 ATR refused); give-back (all pending results start with 'Expired'; 'Stale' and 'Breakeven · scratch' do not; the clamp covers a bucket change); capKey buckets open 20:00 / 02:00 / 09:30 / 13:30; arming on the confirming candle (plan exists at S+2, first dip to the CE fills at S+3); stop-bar re-base and rebaseBar (apart from defects-4); late window; labelX (27 on 1m: lines to +5, histogram +6..+26); Day row; dotted 'not saved' idea; pvSlot (apart from defects-5).

UNDOCUMENTED BUT HARMLESS: the new clause at 1390 is trivially true for an opposite-direction active plan, so that opposite sweep now re-bases under a live plan (it did not before). `not isHtf` at 1629 also exempts the 3m / 5m slots (README says 15m+); storage stays capped at 8 per slot.

NEIGHBOUR TOPICS, one line each: fill accounting (entry booked at the CE while activation is a close beyond the zone, TP1 can already be behind that close) and the OTE float artefact belong to lifecycle; wick-stop plans carry TP1 at 1.5-3 R and a 0.5 ATR risk overnight sits inside the IG spread (lifecycle / scoring); Breaker Retest still arms only 0.25 x 5m-ATR away, and f_cisd returns na on an empty run (funnel); a shadow made redundant by a saved plan stays in 'Filtered · N' (evidence); the label column at +27 bars needs the 30-bar right margin or every plan tab is off-screen, and 'Right Side' HTF boxes (+3..+15) now sit under the histogram; the presentBars tooltip overclaims (only chart-TF gaps are pruned).

BUDGET: all six findings together measure -30 proxy and -1 scope on a private copy, which still passes every check above. Harness and checkers are in /tmp/claude-0/-home-user-claude-code/875ad15f-25a1-50e2-b3f3-c3eab8da639b/scratchpad/r7/defects/ (measure.py, scopecheck.py, scopecheck2.py, fieldcheck.py, exprparse.py, indentcheck.py, globalassign.py, tails.py, builtincheck.py). The repository was not modified and git was not run.
