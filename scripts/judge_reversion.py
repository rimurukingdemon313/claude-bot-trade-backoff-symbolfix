"""Judge the reversion audit exactly as docs/EXPERIMENT_REVERSION.md fixes it.

Reads the per-symbol JSON reports written by
`scripts/backtest_offline.py --strategy reversion --measure-edge --json`
and applies the pre-registered rule, pooled across every symbol:

    PASS = held-out avgR > 0 AND held-out t > 2.0 AND design avgR > 0

with the split at 2017-01-01 by entry time. The threshold is written
here, not taken as an argument: a threshold that can be passed on the
command line is one that can be moved after the result is seen.

Usage:
    python3 scripts/judge_reversion.py REPORT.json [REPORT.json ...]
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.research.trend_following import Summary  # noqa: E402  (one t-statistic, not two)

SPLIT = datetime(2017, 1, 1)
PASS_T = 2.0
EXPECTED_SYMBOLS = 12


def main(paths: list[str]) -> int:
    trades: list[dict] = []
    symbols: dict[str, str] = {}
    for raw in paths:
        for entry in json.loads(Path(raw).read_text()):
            symbol = entry.get("name")
            if entry.get("strategy") != "reversion":
                raise SystemExit(f"{raw}: {symbol} was run as {entry.get('strategy')!r}, not reversion")
            if symbol in symbols:
                raise SystemExit(f"{symbol} appears in both {symbols[symbol]} and {raw}; refusing to double count")
            records = entry.get("tradeRecords") or []
            if len(records) != entry.get("trades"):
                raise SystemExit(f"{raw}: {symbol} reports {entry.get('trades')} trades but holds {len(records)}")
            symbols[symbol] = raw
            trades.extend(records)

    def r_of(selection: list[dict]) -> list[float]:
        return [float(t["rMultiple"]) for t in selection if t.get("rMultiple") is not None]

    def entered(trade: dict) -> datetime:
        return datetime.fromisoformat(trade["entryTime"]).replace(tzinfo=None)

    design = Summary.of(r_of([t for t in trades if entered(t) < SPLIT]))
    held = Summary.of(r_of([t for t in trades if entered(t) >= SPLIT]))
    everything = Summary.of(r_of(trades))

    def line(summary: Summary) -> str:
        if summary.n == 0:
            return "n=0 (no trades - nothing measured)"
        t = "n/a" if summary.t is None else f"{summary.t:+.2f}"
        return (f"n={summary.n:>6}  win={summary.win_rate * 100:5.1f}%  "
                f"avgR={summary.avg_r:+.3f}  sumR={summary.sum_r:+9.1f}  t={t}")

    print("=" * 78)
    print("REVERSION AUDIT — judged against docs/EXPERIMENT_REVERSION.md")
    print("=" * 78)
    print(f"symbols  : {len(symbols)} ({', '.join(sorted(symbols))})")
    if len(symbols) != EXPECTED_SYMBOLS:
        print(f"WARNING  : the pre-registration covers {EXPECTED_SYMBOLS} symbols; "
              f"{len(symbols)} were supplied. The verdict below is INCOMPLETE.")
    print(f"all      : {line(everything)}")
    print(f"design   : {line(design)}   (entered < {SPLIT.date()})")
    print(f"held-out : {line(held)}   (entered >= {SPLIT.date()})")
    c1 = held.avg_r is not None and held.avg_r > 0
    c2 = held.t is not None and held.t > PASS_T
    c3 = design.avg_r is not None and design.avg_r > 0
    print(f"(1) held-out avgR > 0   : {'PASS' if c1 else 'FAIL'}")
    print(f"(2) held-out t > {PASS_T}    : {'PASS' if c2 else 'FAIL'}")
    print(f"(3) design avgR > 0     : {'PASS' if c3 else 'FAIL'}")
    complete = len(symbols) == EXPECTED_SYMBOLS
    verdict = "PASSED" if c1 and c2 and c3 else "FAILED"
    print(f"VERDICT  : {verdict}{'' if complete else ' (INCOMPLETE — not the pre-registered test)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
