"""Re-derive every trade of the trend-following run from the raw CSVs.

`docs/EXPERIMENT_TREND_FOLLOWING.md` reports that each of the 837 trades
was checked by a script that imports NOTHING from the engine it checks:
its own ATR, its own signal tests, its own stop / gap / exit logic, its own
R arithmetic, and a bar-by-bar search for any entry, exit or reversal the
engine should have taken and did not. This is that script. If the engine
and this file ever disagree, one of them is wrong, and the run is not
evidence until it is known which.

Usage:
    python3 scripts/trend_research.py --data DIR --json report.json
    python3 scripts/verify_trend_trades.py DIR report.json

Exits non-zero on any discrepancy.
"""

import csv, json, sys, math
from datetime import date
from pathlib import Path

root = Path(sys.argv[1]); report = json.loads(Path(sys.argv[2]).read_text())
SCALE = lambda s: 100 if s.startswith("XAU") else 1000 if s.endswith("JPY") else 100000
def load(sym):
    rows = list(csv.DictReader(open(root / sym / f"{sym}d1.csv")))
    sc = SCALE(sym)
    return [(date.fromisoformat(r["Date"]), float(r["open"])/sc, float(r["high"])/sc, float(r["low"])/sc, float(r["close"])/sc) for r in rows]
data = {p.name: load(p.name) for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")}

def atr20(b, i):
    trs = []
    for k in range(i - 19, i + 1):
        _, o, h, l, c = b[k]; pc = b[k-1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs) / 20
def sma(b, i, n): return sum(x[4] for x in b[i-n+1:i+1]) / n
def costs(sym):
    if sym.startswith("XAU"): return 0.30, 0.10, 0.07
    pip = 0.01 if sym.endswith("JPY") else 0.0001
    return 0.8*pip, 0.3*pip, 0.7*pip

K = {"C1_donchian_55_20": 2.0, "C2_tsmom_252": 3.0, "C3_sma_50_200": 3.0}
problems = []; checked = 0
for cand, trades in report["trades"].items():
    by_sym = {}
    for t in trades: by_sym.setdefault(t["symbol"], []).append(t)
    for sym, ts in by_sym.items():
        b = data[sym]; sp, sl, cm = costs(sym)
        ts.sort(key=lambda t: t["entryIndex"]); prev_exit = -1
        for t in ts:
            checked += 1
            d = 1 if t["direction"] == "LONG" else -1
            s, e, x = t["signalIndex"], t["entryIndex"], t["exitIndex"]
            err = lambda m: problems.append(f"{cand} {sym} entry {b[e][0]}: {m}")
            if e != s + 1: err("entry is not the bar after the signal")
            if e < prev_exit: err("overlaps the previous trade")
            prev_exit = x
            if abs(t["entryPrice"] - b[e][1]) > 1e-12: err("entry price is not the open")
            a = atr20(b, s)
            if abs(t["atr"] - a) > 1e-9 * max(1, a): err(f"ATR {t['atr']} vs independent {a}")
            stop = b[e][1] - d * K[cand] * a
            if abs(t["stop"] - stop) > 1e-9: err("stop misplaced")
            # signal condition at s
            c = b[s][4]
            if cand.startswith("C1"):
                hi = max(r[2] for r in b[s-55:s]); lo = min(r[3] for r in b[s-55:s])
                if not ((d == 1 and c > hi) or (d == -1 and c < lo)): err("no 55-bar breakout at the signal")
            elif cand.startswith("C2"):
                if b[s+1][0].month == b[s][0].month: err("signal bar is not a month-end")
                ret = c / b[s-252][4] - 1
                if (ret > 0) != (d == 1): err("direction disagrees with the 252-bar return")
            else:
                f, sl_, pf, ps = sma(b, s, 50), sma(b, s, 200), sma(b, s-1, 50), sma(b, s-1, 200)
                if not ((d == 1 and f > sl_ and pf <= ps) or (d == -1 and f < sl_ and pf >= ps)): err("no cross at the signal")
            # stop never touched strictly between entry and exit
            for k in range(e, x):
                _, o, h, l, cl = b[k]
                if k > e and ((d == 1 and o <= stop) or (d == -1 and o >= stop)): err(f"gap through stop at {b[k][0]} ignored"); break
                if (d == 1 and l <= stop) or (d == -1 and h >= stop): err(f"stop touched at {b[k][0]} ignored"); break
            # exit consistency
            _, o, h, l, cl = b[x]; r = t["exitReason"]
            if r == "STOP_GAP" and not (abs(t["exitPrice"] - o) < 1e-12 and ((d == 1 and o <= stop) or (d == -1 and o >= stop))): err("bad STOP_GAP")
            if r == "STOP" and not (abs(t["exitPrice"] - stop) < 1e-9 and ((d == 1 and l <= stop) or (d == -1 and h >= stop))): err("bad STOP")
            if r in ("SIGNAL_EXIT", "FLIP") and abs(t["exitPrice"] - o) > 1e-12: err("signal exit not at the open")
            if r == "END_OF_DATA" and x != len(b) - 1: err("END_OF_DATA not on the last bar")
            # R from scratch
            fill_in = b[e][1] + d * (sp + sl); fill_out = t["exitPrice"] - d * (sp + sl)
            swap = 0.01 * a * (x - e)
            rr = (d * (fill_out - fill_in) - cm - swap) / (K[cand] * a)
            if abs(rr - t["r"]) > 1e-9: err(f"R {t['r']} vs independent {rr}")
print(f"checked {checked} trades, {len(problems)} problems")
for p in problems[:30]: print(" ", p)

# ---- missed signals: every bar's decision, re-derived independently ----
missed = []
for cand, trades in report["trades"].items():
    for sym, b in data.items():
        ts = sorted((t for t in trades if t["symbol"] == sym), key=lambda t: t["entryIndex"])
        last = len(b) - 1
        signals = {t["signalIndex"] for t in ts}
        held = {}  # bar k -> trade held at the close of k
        for t in ts:
            for k in range(t["entryIndex"], t["exitIndex"]):
                held[k] = t
        for k in range(0, last):
            c = b[k][4]
            t = held.get(k)
            if cand.startswith("C1"):
                if k < 55: continue
                hi = max(r[2] for r in b[k-55:k]); lo = min(r[3] for r in b[k-55:k])
                if t is None:
                    if (c > hi or c < lo) and k not in signals: missed.append(f"{cand} {sym} {b[k][0]}: breakout while flat, no entry")
                else:
                    d = 1 if t["direction"] == "LONG" else -1
                    xl = min(r[3] for r in b[k-20:k]); xh = max(r[2] for r in b[k-20:k])
                    fires = (d == 1 and c < xl) or (d == -1 and c > xh)
                    if fires and t["exitIndex"] != k + 1: missed.append(f"{cand} {sym} {b[k][0]}: exit signal ignored")
                    if not fires and t["exitIndex"] == k + 1 and t["exitReason"] in ("SIGNAL_EXIT", "FLIP"): missed.append(f"{cand} {sym} {b[k][0]}: exit without a signal")
            elif cand.startswith("C2"):
                if k < 252 or b[k+1][0].month == b[k][0].month: continue
                ret = c / b[k-252][4] - 1; want = 1 if ret > 0 else -1 if ret < 0 else 0
                have = 0 if t is None else (1 if t["direction"] == "LONG" else -1)
                if want != have and t is None and k not in signals: missed.append(f"{cand} {sym} {b[k][0]}: month-end entry missed")
                if want != have and t is not None and t["exitIndex"] != k + 1: missed.append(f"{cand} {sym} {b[k][0]}: month-end flip missed")
                if want == have and t is not None and t["exitIndex"] == k + 1 and t["exitReason"] == "FLIP": missed.append(f"{cand} {sym} {b[k][0]}: flip without a sign change")
            else:
                if k < 200: continue
                f, s_, pf, ps = sma(b, k, 50), sma(b, k, 200), sma(b, k-1, 50), sma(b, k-1, 200)
                cross = 1 if (f > s_ and pf <= ps) else -1 if (f < s_ and pf >= ps) else 0
                have = 0 if t is None else (1 if t["direction"] == "LONG" else -1)
                if cross and cross != have:
                    if t is None and k not in signals: missed.append(f"{cand} {sym} {b[k][0]}: cross while flat, no entry")
                    if t is not None and t["exitIndex"] != k + 1: missed.append(f"{cand} {sym} {b[k][0]}: opposite cross ignored")
# ---- a reversal is two events: the old position closes AND a new one opens ----
# Without this, deleting a trade that began with a FLIP goes unnoticed: the
# previous trade still exits correctly at that bar, and the missed-signal
# scan above sees a position held there, so it asks for nothing more.
for cand, trades in report["trades"].items():
    starts = {(t["symbol"], t["entryIndex"], t["direction"]) for t in trades}
    for t in trades:
        if t["exitReason"] == "FLIP":
            opposite = "SHORT" if t["direction"] == "LONG" else "LONG"
            if (t["symbol"], t["exitIndex"], opposite) not in starts:
                missed.append(f"{cand} {t['symbol']} {t['exitDate']}: reversed, but no opposite trade opened")

print(f"missed-signal check: {len(missed)} problems")
for m in missed[:30]: print(" ", m)
sys.exit(1 if problems or missed else 0)
