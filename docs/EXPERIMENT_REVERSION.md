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

Run once per symbol, on the engine committed with this document
(1bcbbd8):
`python3 scripts/backtest_offline.py --data <ejtraderLabs/historical-data>
--symbol <SYM> --measure-edge --strategy reversion --json <SYM>.json`.
Nothing the backtest loads changed before the runs except version
labels, which no decision reads. Each process loads the strategy code
when it starts, and every one had started before the display-only edit
in 29ac50e. Four symbols ran at a time, about 55 minutes each. The last
four were stopped ten minutes in by the session's two-hour limit on a
background command, before any had written a result. They were re-run
from the start with the same script.

### Verdict: **FAILED** — the mode took no trade at all

| Symbol | M15 bars processed | Candidates refused at scoring | Trades |
|---|---|---|---|
| AUDJPY | 230,150 | 60,692 | 0 |
| AUDUSD | 230,150 | 59,586 | 0 |
| EURCHF | 230,150 | 64,075 | 0 |
| EURGBP | 230,150 | 62,642 | 0 |
| EURJPY | 230,150 | 60,463 | 0 |
| EURUSD | 230,150 | 60,291 | 0 |
| GBPJPY | 230,150 | 61,413 | 0 |
| GBPUSD | 230,150 | 60,226 | 0 |
| USDCAD | 230,150 | 58,353 | 0 |
| USDCHF | 230,150 | 60,896 | 0 |
| USDJPY | 230,150 | 61,286 | 0 |
| XAUUSD | 230,150 | 62,784 | 0 |
| **All** | **2,761,800** | **732,707** | **0** |

`scripts/judge_reversion.py`, unchanged since this document was
committed, over all twelve reports:

```
symbols  : 12 (AUDJPY, AUDUSD, EURCHF, EURGBP, EURJPY, EURUSD, GBPJPY, GBPUSD, USDCAD, USDCHF, USDJPY, XAUUSD)
all      : n=0 (no trades - nothing measured)
design   : n=0 (no trades - nothing measured)   (entered < 2017-01-01)
held-out : n=0 (no trades - nothing measured)   (entered >= 2017-01-01)
(1) held-out avgR > 0   : FAIL
(2) held-out t > 2.0    : FAIL
(3) design avgR > 0     : FAIL
VERDICT  : FAILED
```

With no trade there is no average and no t-statistic, so all three
conditions fail. The prior anticipated a negative expectancy. The result
is no expectancy at all. Nothing was learned about whether fading a
sweep has an edge, because the mode never got as far as placing a trade.

### Why: the scorer refuses every candidate this mode builds

The mode found plenty. Between 58,353 and 64,075 candidates per symbol
reached the scorer, 732,707 in all, and every one was refused there.

- The mode's `SetupCandidate` never carries a point of interest. It has
  set `point_of_interest=None` since its first commit, 3cda420.
- The scorer scores a missing point of interest as an entry zone of 0.
  The entry zone is one of its three `CRITICAL_COMPONENTS`, so a zero
  there is a hard gate rather than a low score: "gate: entry_zone is
  absent".
- That gate predates the mode. It was in this build's first commit,
  8de6b9f, then worded "missing trigger or entry zone".

So the outcome was decided by construction, not by price. The mode has
never been able to trade, in a backtest or live, while its profile told
the operator to expect "several a day across a wide symbol list".

This was checked directly rather than inferred. On the last 6,000
EURUSD M15 bars, with the scorer wrapped to record which gate refused
each candidate, 1,347 candidates were scored. All 1,347 were refused by
"entry_zone is absent".

The gate is not the only obstacle. On the same probe the candidates'
totals ran from 31.4 to 55.1, median 42.1, against the B tier's 56. So
removing the gate alone would still have produced no trade there. That
is one window of one symbol: a description, not a measurement of what a
repaired mode would do.

### Where the other refusals went (a description; nothing is selected from it)

Pooled over the twelve symbols:

| Refusal, as the harness buckets it | Count |
|---|---|
| SELL reversion refused | 859,010 |
| BUY reversion refused | 849,213 |
| refused at scoring ("below tier") | 732,707 |
| no liquidity sweep confirmed within the last 3 bars | 192,225 |
| the sweep wick sits the wrong side of price | 48,539 |
| M15 regime not tradeable | 10,427 |
| reversion R:R below 1:1.5 | 1 |

"BUY/SELL reversion refused" merges two causes, because the harness
buckets a reason by the text before its first colon. One cause is price
too close to the range extreme it would trade toward. The other is an H1
trend the trade would fade.

### What follows — as fixed in advance

- FAIL is recorded. No parameter is changed and no filter is derived.
- In particular, the mode is **not repaired**. Giving it an entry zone,
  or giving the scorer an exception for it, would make it trade for the
  first time. That would be a new strategy that has never been measured,
  which is what this audit exists to prevent. Testing the reversion idea
  would need its own pre-registration, and the probe above already shows
  its scores below tier B.
- What changed is what the operator is told. The dashboard promised
  "several a day". It now shows, beside the switch, that the mode cannot
  trade (29ac50e). Tests pin this so it fails the day it stops being
  true: `StrategyProfile.limitation` and `tests/test_strategies.py`.

Both modes the bot can run have now been measured on real history. SMC
trades, and loses after costs (t = −9.29). Sweep reversion does not
trade.
