# Pre-registration: does a published trend-following rule survive this test?

**Committed before the research engine exists and before any candidate
has been run.** The commit timestamp is the evidence.

---

## Why these candidates, and not more

The SMC strategy was measured on 14,594 trades and shown to have no edge,
even before costs (`EXPERIMENT_HISTORICAL_EDGE.md`). The obvious next move
— try many strategies and keep whichever tests best — is the one move
guaranteed to produce a false result. With enough candidates, one will
look good on nine years of history by chance alone, and it will fail on
the tenth.

So the search space is fixed here, small, and chosen from published work
rather than from this data:

- **Trend following / time-series momentum** is the family with the
  longest documented record in currencies (e.g. Moskowitz, Ooi & Pedersen,
  *Time Series Momentum*, 2012; Hurst, Ooi & Pedersen, *A Century of
  Evidence on Trend-Following Investing*). It trades on daily bars, so
  stops are wide — and the SMC result showed cost per R is what destroys
  an intraday strategy.
- **Parameters are the canonical published ones.** None is tuned here. A
  parameter chosen by looking at this data would be a degree of freedom
  spent on fitting it (rule 12).

Other documented FX premia — carry, value — need interest-rate or macro
data this dataset does not have. They are not tested, and not claimed.

**Prior expectation, stated before running:** the 2012–2022 decade is
widely reported as a difficult one for currency trend following. A null
result would be unsurprising and must be reported as one.

---

## Candidates (exactly three)

All daily bars. A signal is computed on the CLOSED bar i and filled at the
OPEN of bar i+1. ATR is ATR(20).

**C1 — Donchian breakout (Turtle System 2).**
Long when the close exceeds the highest high of the previous 55 bars;
short when it falls below the lowest low of the previous 55. Initial stop
2 × ATR. Exit when the close crosses the 20-bar channel the other way
(long: close below the previous 20-bar low).

**C2 — Time-series momentum (Moskowitz–Ooi–Pedersen).**
At each month's last bar: long if the 252-bar return is positive, short
if negative. Held until the next month-end re-evaluation, which holds,
flips or keeps it. Protective stop 3 × ATR from entry.

**C3 — Moving-average trend (50/200).**
Long while SMA(50) > SMA(200), short while below; enter on the cross,
exit on the opposite cross. Protective stop 3 × ATR.

One position per instrument per candidate. No pyramiding.

---

## Costs — conservative, fixed now

| | FX | Gold |
|---|---|---|
| spread (paid at entry and exit) | 0.8 pip | $0.30 |
| slippage (every fill, adverse) | 0.3 pip | $0.10 |
| commission (round trip, price-equivalent) | 0.7 pip | $0.07 |
| **swap / financing** | **1% of ATR per bar held, charged in BOTH directions** | same |

The swap line is an assumption and says so. The dataset has no rate data,
and a position held for weeks pays real financing that can be large. It
is charged against both longs and shorts because retail brokers mark up
both sides. The verdict uses it; a no-swap run is reported as sensitivity
only.

Fills are pessimistic: a stop that the day gaps through fills at the
open, not the stop; a bar that touches the stop and would also trigger
the exit resolves as the stop.

---

## Split and pass rule

- **Design:** trades entered before 2017-01-01.
- **Held-out:** trades entered on or after 2017-01-01.

A candidate **PASSES** only if, pooled across all twelve instruments:

1. held-out avgR (after all costs including swap) **> 0**, AND
2. held-out t-statistic **> 2.39** — the Bonferroni threshold for three
   candidates at 5%, because testing three raises the odds that one
   clears 2.0 by luck, AND
3. design-period avgR **> 0**, so the result is not one lucky regime.

If more than one passes, the one with the higher **design-period** t is
chosen. The held-out result is never used to choose.

**If none passes, the report says none passed, and no further candidates
are added in this round.** Searching until something clears the bar is
exactly the failure this document exists to prevent.

---

## Statistical power, stated in advance

Daily trend rules trade rarely — perhaps 3–10 trades per instrument per
year. Across twelve instruments and five held-out years, that is a few
hundred trades. Trend-following R is fat-tailed (many small losses, few
large wins), so its standard deviation is high, and a real edge of 0.1R
per trade might not reach t = 2.39 on that sample.

So a FAIL here has two possible meanings: no edge, or too few trades to
see one. **Both mean the same thing for the account: not deployable.**
A strategy whose edge cannot be distinguished from zero on five years of
twelve instruments is not one to put money behind.

---

## If one passes

It is then implemented as a real strategy in the bot (rule 14): it
proposes a priced candidate, and `risk/engine.py` alone sizes and
approves it, under the bot's own limits (max three open positions,
correlation caps), which this research does not model. It is re-tested
through that real code path before it is ever enabled, and the demo
account comes after that — never before.

---

## Implementation notes — fixed before any candidate ran on real prices

Committed together with the engine (`bot/research/trend_following.py`),
its tests (`tests/test_trend_research.py`) and the runner
(`scripts/trend_research.py`), and before the runner has been pointed at
the real dataset. They settle what the text above leaves open. None of
them changes a candidate, a parameter, a cost figure or the pass rule.

**Costs.**
- "Spread (paid at entry and exit)" is read literally: the full quoted
  spread on **every** fill, entry and exit. That charges about one spread
  more per round trip than a broker would, which is the conservative
  reading. Half a spread per fill is printed as a sensitivity and is not
  the verdict.
- Slippage: on every fill, adverse, including stops and gap fills.
- Commission: once per round trip.
- Swap: 1% of the trade's own ATR (taken at the signal bar) for every
  daily rollover the position is held through, which is the exit bar's
  index minus the entry bar's. A trade opened and stopped on the same bar
  pays none. Charged against longs and shorts alike.

**R.** The move from the entry fill to the exit fill, minus commission and
swap, divided by the planned risk: stop multiple × ATR(20) at the signal
bar. The stop is placed from the raw open the entry fills at. A stopped
trade therefore loses a little more than 1R, and a gap through the stop
loses more.

**ATR(20)** is the repository's own `atr_series`: the simple mean of the
last twenty true ranges, the same one the SMC engine uses.

**Order of events inside a bar:** a gap through a carried stop at the open,
then the fill of whatever the previous close decided, then the intrabar
stop, then the close's decision for the next open. So a bar that touches
the stop and would also trigger the exit resolves as the stop, as written.

**End of data.** A position still open at the last bar (2022-03-04) is
closed at that close, paying exit costs, labelled END_OF_DATA, and
counted. Dropping it would quietly remove the long-running trades this
family depends on; keeping it marks them where the data ends.

**C1.** A close beyond the opposite 55-bar extreme is both an exit (it is
also beyond the 20-bar channel) and an entry, so it reverses the
position. A fresh breakout in the direction already held is ignored.

**C2.** "The month's last bar" is the last trading bar of each calendar
month in the data's own calendar. Knowing that a bar is the last of its
month is calendar knowledge, available in advance in real time; no price
after the signal bar is read. A position stopped mid-month waits flat for
the next month-end. A 252-bar return of exactly zero means flat.

**C3.** "Enter on the cross" means only on a cross bar: nothing is entered
at the start of the data just because the fast average is already above
the slow one, and after a stop the rule waits for the next cross.

**Data.** ejtraderLabs/historical-data daily bars, twelve instruments,
2,400 bars each, 2012-11/12 → 2022-03-04, Monday to Friday only, no
duplicates, no inconsistent bars. One gap matters: **EURCHF has no bars
between 2014-12-31 and 2015-01-19**, which spans the Swiss National Bank
removing its floor on 2015-01-15. A position held across it is treated by
the gap rule (filled at the 2015-01-19 open). This lies in the design
period. The runner prints every EURCHF position open across that date and
the design result with and without it; if condition (3) depends on that
one event, the report says so.

**Warm-up.** Each rule's first possible signal is after its own lookback
— C1 about March 2013, C3 about September 2013, C2 at the end of December
2013 — so the design period is roughly three to four years and the
held-out period five years and two months.

**Prices** are scaled from the files' integer points with the same guard
the offline SMC backtest uses, which refuses an ambiguous scale rather
than guessing, and the scale and last close are printed on every run.

**What the runner reports besides the verdict:** exit reasons, holding
times and the gross / friction / swap decomposition of mean R per
candidate; per-symbol results for the DESIGN period only; and, only for a
candidate that has already passed the pooled rule, its held-out result per
symbol, as information. Nothing is chosen from any of these.

---

## RESULTS

Run once, on commit 6c0d45d's engine, unchanged:
`python3 scripts/trend_research.py --data <ejtraderLabs/historical-data>`.
Twelve instruments, 2,400 daily bars each, 837 trades in all.

### Verdict — pre-registered costs, pooled

| Candidate | Period | Trades | Win | avgR | t | |
|---|---|---|---|---|---|---|
| C1 Donchian 55/20 | design | 200 | 22.0% | −0.139 | −0.78 | |
| | **held-out** | **262** | 24.8% | **−0.290** | **−3.19** | **FAILED** (1), (2), (3) |
| C2 TSMOM 252 | design | 77 | 27.3% | +0.143 | +0.44 | |
| | **held-out** | **150** | 20.0% | **−0.376** | **−2.90** | **FAILED** (1), (2) |
| C3 SMA 50/200 | design | 56 | 21.4% | +0.321 | +0.68 | |
| | **held-out** | **92** | 25.0% | **−0.298** | **−1.53** | **FAILED** (1), (2) |

**NONE PASSED.** As fixed in advance, no further candidates are added in
this round, and nothing is implemented in the bot.

This is not the power problem the document warned about. That would have
been a positive held-out average too small to clear t = 2.39. Instead
every held-out average is **negative**, and two of the three are
significantly negative: the rules lost money out of sample, they did not
merely fail to prove they made it.

### Where the loss comes from

| | design gross | held-out gross | friction | swap |
|---|---|---|---|---|
| C1 | +0.024 | −0.122 | ~0.02 | ~0.145 |
| C2 | +0.587 | −0.042 | ~0.014 | 0.43 / 0.32 |
| C3 | +0.719 | +0.091 | 0.013 | ~0.38 |

(R per trade, before and after the two cost lines; the net is gross minus
both.)

- Spread, slippage and commission are small on daily bars (≈0.01–0.02R),
  as the document expected. Financing is not: a trend trade held for
  weeks pays about 0.15–0.43R of swap.
- But the verdict does **not** rest on the swap assumption. With swap set
  to zero — the sensitivity run — held-out avgR is C1 −0.144 (t −1.46),
  C2 −0.057 (t −0.39), C3 +0.077 (t +0.33). No candidate would pass
  without financing either. The gross signal out of sample is roughly
  nothing.
- Half a spread per fill instead of a whole one moves every figure by
  under 0.01R. The reading of "paid at entry and exit" decided nothing.

### The two positive design periods rest on one event

C2 and C3 were both short EURCHF across the SNB's removal of the floor on
2015-01-15 — C2 from 2014-02-03 (+6.65R), C3 from 2013-11-26 (+13.46R).

| Design avgR | with that trade | without it |
|---|---|---|
| C2 | +0.143 (t +0.44) | +0.057 (t +0.18) |
| C3 | +0.321 (t +0.68) | +0.082 (t +0.20) |

So condition (3), the only one C2 and C3 met, was met largely by one
trade on one day that the data does not even contain (EURCHF has no bars
between 2014-12-31 and 2015-01-19). It changes no verdict — both failed
on the held-out period regardless — and it is recorded so that nobody
later reads "positive design period" as a strength.

### Held-out by year — no rescuing regime

Held-out avgR by entry year was negative in five of six years for C1 and
C3, and four of six for C2. No year shows a sustained positive run that a
filter could claim to isolate, and looking for one now would be choosing
on held-out data.

### Checks behind the numbers

- Every one of the 837 trades was re-derived from the raw CSVs by an
  independent script that imports nothing from the engine
  (`scripts/verify_trend_trades.py`) — its own ATR, signal tests,
  stop/gap/exit logic and R — and every bar was re-checked for an entry,
  exit or reversal the engine should have taken and did not. **0
  discrepancies, 0 missed signals.** The verifier was itself tested
  against three deliberately corrupted reports (one R nudged, one stop
  moved, one trade deleted) and caught each; the deleted trade exposed a
  gap in its first version — a trade that began with a reversal could
  vanish unnoticed — which was closed before the clean result above was
  re-confirmed.
- Price scales were derived and printed per symbol (every last close
  matches the real 2022-03-04 market).
- Warm-up: first trades were C1 2013-02-18, C3 2013-09-11 and C2
  2013-12-02. The implementation notes said "end of December 2013" for C2;
  the first month-end past the lookback was in fact 29 November. A
  description, not a rule, and it changed nothing.

### What this means

Across this repository there are now four rule families measured on the
same decade of real prices with fixed costs and a held-out period: SMC on
M15 (14,594 trades, t = −9.29, no gross edge even at zero cost), and the
three most-documented daily trend-following rules (all negative out of
sample). None shows an edge that survives costs, and none shows a gross
edge worth paying costs for.

The honest consequence for the account is the one rule 8 already
states: the system has no strategy that has earned the right to risk
money. NO TRADE is not a failure to find one; on this evidence it is the
correct output.
