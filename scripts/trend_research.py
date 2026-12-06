"""Run the pre-registered trend-following test and print its verdict.

Applies `docs/EXPERIMENT_TREND_FOLLOWING.md` exactly as written, through
`bot/research/trend_following.py`:

* three candidates, canonical parameters, none tuned;
* the pre-registered costs, including financing charged in both
  directions — the VERDICT uses these and nothing else;
* design < 2017-01-01 <= held-out, split by entry date;
* PASS = held-out avgR > 0 AND held-out t > 2.39 AND design avgR > 0.

Sensitivity runs (no swap; half a spread per fill) are printed under a
heading that says they are not the verdict. Per-symbol breakdowns are
printed for the DESIGN period only; the held-out period is shown per
symbol only for a candidate that has already passed on the pooled rule,
and only as information — nothing is chosen from it.

Data: ejtraderLabs/historical-data daily bars (public, ends 2022). Not
this broker's prices; evidence about a rule's shape, not this account's
P/L.

Usage:
    python3 scripts/trend_research.py --data DIR [--json OUT]
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backtest_offline import _scale_for  # noqa: E402  (the same scale guard, not a copy)

from bot.marketdata.candles import Candle  # noqa: E402
from bot.research.trend_following import (  # noqa: E402
    CANDIDATES,
    PASS_T,
    SPLIT_DATE,
    Costs,
    Summary,
    Trade,
    Verdict,
    half_spread_per_fill,
    judge,
    preregistered_costs,
    run_candidates,
    without_swap,
)

#: The Swiss National Bank removed the EURCHF floor on this day. The
#: dataset has no EURCHF bars between 2014-12-31 and 2015-01-19.
SNB_DAY = date(2015, 1, 15)


def load_daily(path: Path, symbol: str) -> tuple[list[Candle], float]:
    rows: list[tuple[datetime, float, float, float, float]] = []
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                day = date.fromisoformat(row["Date"][:10])
                rows.append(
                    (
                        datetime(day.year, day.month, day.day, tzinfo=timezone.utc),
                        float(row["open"]),
                        float(row["high"]),
                        float(row["low"]),
                        float(row["close"]),
                    )
                )
            except (KeyError, ValueError):
                continue  # dropped and visible in the count, never interpolated
    if not rows:
        raise SystemExit(f"{path}: no usable rows")
    closes = sorted(item[4] for item in rows)
    scale = _scale_for(symbol, closes[len(closes) // 2])
    rows.sort(key=lambda item: item[0])
    candles = [
        Candle(stamp, o / scale, h / scale, lo / scale, c / scale, 0.0, "D1")
        for stamp, o, h, lo, c in rows
    ]
    return candles, scale


def fmt(summary: Summary) -> str:
    if summary.n == 0:
        return "n=    0  (no trades — nothing measured)"
    t = "  n/a" if summary.t is None else f"{summary.t:+5.2f}"
    return (
        f"n={summary.n:>5}  win={summary.win_rate * 100:5.1f}%  avgR={summary.avg_r:+.3f}  "
        f"sumR={summary.sum_r:+8.1f}  t={t}"
    )


def run(
    data: dict[str, list[Candle]],
    costs_for: Callable[[str], Costs],
) -> dict[str, list[Trade]]:
    pooled: dict[str, list[Trade]] = {cls.name: [] for cls in CANDIDATES}
    for symbol, bars in data.items():
        for name, trades in run_candidates(symbol, bars, costs_for(symbol)).items():
            pooled[name].extend(trades)
    return pooled


def print_verdict(verdict: Verdict) -> None:
    for entry in verdict.candidates:
        print(f"\n{entry.candidate}")
        print(f"  all       : {fmt(entry.all)}")
        print(f"  design    : {fmt(entry.design)}   (entered < {SPLIT_DATE})")
        print(f"  held-out  : {fmt(entry.held_out)}   (entered >= {SPLIT_DATE})")
        print(f"  (1) held-out avgR > 0      : {'PASS' if entry.held_out_positive else 'FAIL'}")
        print(f"  (2) held-out t > {PASS_T}     : {'PASS' if entry.held_out_significant else 'FAIL'}")
        print(f"  (3) design avgR > 0        : {'PASS' if entry.design_positive else 'FAIL'}")
        print(f"  VERDICT: {'PASSED' if entry.passed else 'FAILED'}")


def describe(name: str, trades: list[Trade]) -> None:
    """How the candidate traded — mechanics, not performance by bucket."""

    if not trades:
        print(f"  {name}: no trades")
        return
    reasons = Counter(trade.exit_reason for trade in trades)
    held = sorted(trade.bars_held for trade in trades)
    friction = sum(trade.friction_r for trade in trades) / len(trades)
    swap = sum(trade.swap_r for trade in trades) / len(trades)
    gross = sum(trade.gross_r for trade in trades) / len(trades)
    print(f"  {name}")
    print(f"    exits        : {dict(sorted(reasons.items()))}")
    print(f"    bars held    : median {held[len(held) // 2]}, max {held[-1]}")
    print(f"    mean R       : gross {gross:+.3f}  - friction {friction:.3f}  - swap {swap:.3f}"
          f"  = net {gross - friction - swap:+.3f}")
    per_symbol = Counter(trade.symbol for trade in trades)
    print(f"    trades/symbol: {dict(sorted(per_symbol.items()))}")


def snb_check(name: str, trades: list[Trade]) -> None:
    """The one event in the data a decade of averages can hide behind."""

    exposed = [
        trade
        for trade in trades
        if trade.symbol == "EURCHF" and trade.entry_date <= SNB_DAY <= trade.exit_date
    ]
    if not exposed:
        print(f"  {name}: no EURCHF position open across {SNB_DAY}")
        return
    design = [trade for trade in trades if trade.period == "design"]
    without = [trade for trade in design if trade not in exposed]
    for trade in exposed:
        side = "LONG" if trade.direction > 0 else "SHORT"
        print(f"  {name}: {side} {trade.entry_date} -> {trade.exit_date} "
              f"({trade.exit_reason}) R = {trade.r:+.2f}")
    print(f"    design avgR with it    : {fmt(Summary.of([t.r for t in design]))}")
    print(f"    design avgR without it : {fmt(Summary.of([t.r for t in without]))}")


def by_symbol(trades: list[Trade], period: str) -> None:
    groups: dict[str, list[float]] = {}
    for trade in trades:
        if trade.period == period:
            groups.setdefault(trade.symbol, []).append(trade.r)
    for symbol in sorted(groups):
        print(f"    {symbol:8} {fmt(Summary.of(groups[symbol]))}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trend_research")
    parser.add_argument("--data", required=True, help="directory of <SYMBOL>/<symbol>d1.csv")
    parser.add_argument("--json", default="", help="write every trade and the verdict here")
    args = parser.parse_args(argv)

    root = Path(args.data)
    symbols = sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))

    print("=" * 78)
    print("PRE-REGISTERED TREND-FOLLOWING TEST — docs/EXPERIMENT_TREND_FOLLOWING.md")
    print("=" * 78)
    print("Data  : ejtraderLabs/historical-data, daily bars. NOT this broker's prices.")
    print("Rules : C1 Donchian 55/20 (2 ATR stop), C2 TSMOM 252 monthly (3 ATR),")
    print("        C3 SMA 50/200 cross (3 ATR). Canonical parameters, none tuned.")
    print("Costs : pre-registered; spread on EVERY fill; swap 1% of ATR per bar held,")
    print("        charged long AND short. The verdict uses these and nothing else.")
    print(f"Rule  : held-out avgR > 0, held-out t > {PASS_T}, design avgR > 0; "
          f"split {SPLIT_DATE}")
    print()

    data: dict[str, list[Candle]] = {}
    for symbol in symbols:
        path = root / symbol / f"{symbol}d1.csv"
        if not path.exists():
            print(f"{symbol:8} SKIPPED — no d1 file")
            continue
        bars, scale = load_daily(path, symbol)
        data[symbol] = bars
        digits = 3 if symbol.endswith("JPY") else 2 if symbol.startswith("XAU") else 5
        print(f"{symbol:8} {len(bars):>5} bars  {bars[0].timestamp.date()} .. "
              f"{bars[-1].timestamp.date()}   scale/{scale:g}   last close "
              f"{bars[-1].close:.{digits}f}")

    pooled = run(data, preregistered_costs)
    verdict = judge(pooled)

    print("\n" + "=" * 78)
    print("VERDICT — pre-registered costs, pooled across all instruments")
    print("=" * 78)
    print_verdict(verdict)
    print()
    if verdict.chosen:
        print(f"CHOSEN (highest DESIGN-period t among passers): {verdict.chosen}")
    else:
        print("NONE PASSED. As fixed in advance, no further candidates are added this round.")

    print("\n" + "-" * 78)
    print("How each candidate traded (mechanics)")
    print("-" * 78)
    for name in sorted(pooled):
        describe(name, pooled[name])

    print("\n" + "-" * 78)
    print(f"EURCHF across the SNB event ({SNB_DAY}) — a gap in the data, in the design period")
    print("-" * 78)
    for name in sorted(pooled):
        snb_check(name, pooled[name])

    print("\n" + "-" * 78)
    print("Per symbol, DESIGN period only (exploratory — nothing is selected from it)")
    print("-" * 78)
    for name in sorted(pooled):
        print(f"  {name}")
        by_symbol(pooled[name], "design")

    for entry in verdict.candidates:
        if entry.passed:
            print(f"\n  {entry.candidate} PASSED pooled; held-out per symbol, for information only:")
            by_symbol(pooled[entry.candidate], "held_out")

    sensitivities = {
        "no swap": lambda symbol: without_swap(preregistered_costs(symbol)),
        "half a spread per fill": lambda symbol: half_spread_per_fill(preregistered_costs(symbol)),
    }
    sensitivity_out = {}
    for label, costs_for in sensitivities.items():
        print("\n" + "-" * 78)
        print(f"SENSITIVITY — {label}. NOT the verdict.")
        print("-" * 78)
        result = judge(run(data, costs_for))
        sensitivity_out[label] = result.as_dict()
        for entry in result.candidates:
            print(f"  {entry.candidate:20} design {fmt(entry.design)}")
            print(f"  {'':20} held   {fmt(entry.held_out)}   "
                  f"{'would pass' if entry.passed else 'would fail'}")

    if args.json:
        payload = {
            "verdict": verdict.as_dict(),
            "sensitivity": sensitivity_out,
            "trades": {name: [trade.as_dict() for trade in trades] for name, trades in pooled.items()},
        }
        Path(args.json).write_text(json.dumps(payload, indent=2, default=str))
        print(f"\nfull report -> {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
