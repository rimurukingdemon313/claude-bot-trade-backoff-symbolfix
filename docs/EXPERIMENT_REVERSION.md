# Pre-registration: does the deployed "reversion" mode have an edge?

**Committed before the mode has been run on any real price.** The commit
timestamp is the evidence. Everything below "RESULTS" is filled in
afterwards and must be judged against what is written here.

---

## Why this is measured, and why it is not a search

The bot can run two strategies and the dashboard selects which. SMC has
been measured on a decade of real prices: 14,594 trades, negative after
costs, and no gross edge even at zero cost
(`EXPERIMENT_HISTORICAL_EDGE.md`). The other mode, **sweep reversion**
(`bot/strategy/reversion.py`, "the high-frequency mode"), has never been
measured on real prices at all. Anyone who switches to it today is
running a strategy nobody has measured.

This is an **audit of a strategy that already exists and can already be
selected**, not a search for a replacement. The trend-following round is
closed (`EXPERIMENT_TREND_FOLLOWING.md`: none passed, nothing added), and
nothing here reopens it. The reversion mode runs exactly as deployed,
default configuration, nothing tuned.

---

## Setup — identical to the SMC historical test, so the two compare

- **Data:** ejtraderLabs/historical-data, M15 and H1, the same twelve
  instruments, 2012-11 → 2022-03.
- **Harness:** `scripts/backtest_offline.py --strategy reversion
  --measure-edge`. The real strategy, the real scorer, risk engine, reward
  objective, spread guard and position management, windowed to the live
  lookback. The only change made to the harness for this experiment is
  that it can now be told which registered strategy proposes; the SMC path
  was re-run before and after that change on 6,000 GBPUSD bars and every
  trade record matched.
- **Costs:** 8 points spread, 3 points slippage, $7 per lot — the SMC
  test's figures.
- **Drawdown halt lifted** for measurement; where the live kill switch
  would have stopped is reported per symbol, as for SMC.
- **Cross rates** from the dataset's own USD pairs (medians), as for SMC.
  They move dollar figures only, never an R multiple.

---

## Split and pass rule

- **Design:** trades entered before **2017-01-01**.
- **Held-out:** trades entered on or after **2017-01-01**.

The mode shows an edge — **PASS** — only if, pooled across all twelve
instruments:

1. held-out avgR **> 0**, AND
2. held-out t-statistic **> 2.0**, AND
3. design-period avgR **> 0**.

One strategy, one test: the threshold is 2.0, with no multiple-comparison
correction to argue about. `scripts/judge_reversion.py` applies exactly
this and nothing else, and is committed with this document.

---

## Prior, stated before running

**Negative.** The mode is built from the same detectors as SMC, whose
signal showed no gross edge even with zero cost (t = +1.68), and it trades
a tighter target (1.5R) behind a stop placed just past an M15 wick, so
each trade pays a larger share of its risk in spread. A null or negative
result would be unsurprising and will be reported as one.

---

## What follows from each outcome — fixed now

- **FAIL:** recorded. Neither strategy the bot can run has shown an edge
  on real history. No parameter is changed in response, and no filter is
  derived from a breakdown of the loss in this round.
- **PASS:** it would justify a forward test on the **DEMO** account and
  nothing more — not a change of default, not a claim of profitability.
  A historical edge on someone else's prices is a reason to look, never a
  promise (rule 13).

## What will NOT be done

- No reversion parameter is tuned on these results, before or after.
- No session, symbol or direction filter is chosen from them.
- Per-symbol results are reported as a description, and nothing is
  selected from them.

---

## RESULTS

(Filled in after the run.)
