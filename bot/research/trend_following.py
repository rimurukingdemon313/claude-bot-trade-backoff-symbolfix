"""The three pre-registered trend-following candidates, and nothing else.

`docs/EXPERIMENT_TREND_FOLLOWING.md` fixed — before this file existed —
which rules are tested, with which parameters, at which costs, and how the
verdict is reached. This module implements that document. It is not a
place to try ideas: a fourth candidate or a tuned parameter added here
would turn a test into a search, and a search over nine years of history
always finds something (the document's first section says why).

Conventions, every one from the pre-registration or from its
implementation notes, which were committed with this file and before any
candidate was run on real prices:

* daily bars; a signal is computed on the CLOSED bar i and filled at the
  OPEN of bar i+1, so a decision never sees the bar it trades on;
* ATR is ATR(20), the same simple mean of true ranges the SMC engine
  uses (`bot.smc.indicators.atr_series`), taken at the signal bar;
* one position per instrument per candidate, no pyramiding;
* a stop the day gaps through fills at the open, not at the stop;
* a bar that touches the stop and would also trigger the exit resolves
  as the stop: the stop is intrabar, the exit waits for the next open.

What R means here: the move from the entry FILL to the exit FILL, minus
commission and financing, divided by the planned risk — the stop multiple
times the ATR at the signal bar. A stopped trade therefore loses a little
more than 1R, which is its costs, and a gap through the stop loses more.
There is no position sizing in this module and none is needed: R is the
unit, and `bot/risk/engine.py` alone would size a real trade (rule 2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Mapping, Protocol, Sequence

from ..marketdata.candles import Candle
from ..smc.indicators import atr_series

ATR_PERIOD = 20

#: Trades ENTERED before this date form the design period; trades entered
#: on or after it are held out. Fixed in the pre-registration.
SPLIT_DATE = date(2017, 1, 1)

#: The held-out t a candidate must exceed: the Bonferroni threshold for
#: three candidates at 5%, as written in the pre-registration. Not a
#: tunable — lowering it after a near miss is the failure it exists for.
PASS_T = 2.39

LONG, FLAT, SHORT = 1, 0, -1


# -- costs ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Costs:
    """Price-unit costs, fixed in advance and never tuned.

    `spread` is charged on EVERY fill, entry and exit alike: the
    pre-registration says "paid at entry and exit", and the implementation
    notes take that literally, as the conservative reading. Half a spread
    per fill is reported as a sensitivity, never used for the verdict.

    `swap_atr_per_bar` is financing: a fraction of the trade's ATR charged
    for every daily rollover the position is held through, against longs
    and shorts alike, because retail brokers mark up both sides. It is an
    assumption — the dataset has no rate data — and it says so.
    """

    spread: float
    slippage: float
    commission: float
    swap_atr_per_bar: float = 0.01


#: The currencies whose pairs the pre-registration's pip costs describe.
_FX_CURRENCIES = frozenset({"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"})


def preregistered_costs(symbol: str) -> Costs:
    """The cost table from the pre-registration, for one instrument."""

    symbol = symbol.upper()
    if symbol == "XAUUSD":
        return Costs(spread=0.30, slippage=0.10, commission=0.07)
    if len(symbol) != 6 or symbol[:3] not in _FX_CURRENCIES or symbol[3:] not in _FX_CURRENCIES:
        # Only currency pairs and gold were costed in advance. Six letters
        # are not enough to be a currency pair (BTCUSD is not one), and
        # inventing a cost for anything else would be a parameter chosen
        # after the fact.
        raise ValueError(f"{symbol!r} has no pre-registered cost; refusing to invent one")
    pip = 0.01 if symbol.endswith("JPY") else 0.0001
    return Costs(spread=0.8 * pip, slippage=0.3 * pip, commission=0.7 * pip)


def without_swap(costs: Costs) -> Costs:
    """Sensitivity only: the pre-registration's no-swap run."""

    return replace(costs, swap_atr_per_bar=0.0)


def half_spread_per_fill(costs: Costs) -> Costs:
    """Sensitivity only: the lighter reading of "paid at entry and exit"."""

    return replace(costs, spread=costs.spread / 2.0)


# -- trades ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Trade:
    candidate: str
    symbol: str
    direction: int
    signal_index: int
    entry_index: int
    entry_date: date
    #: The market price at entry, before any cost: the open of the fill bar.
    entry_price: float
    #: What was actually paid: entry price plus spread and slippage.
    entry_fill: float
    stop: float
    atr: float
    #: The planned risk, stop multiple x ATR. The unit every R is in.
    risk: float
    exit_index: int
    exit_date: date
    exit_price: float
    exit_fill: float
    exit_reason: str
    #: Daily rollovers the position was held through: exit bar minus entry
    #: bar. A trade opened and stopped on the same bar pays no swap.
    bars_held: int
    gross_r: float
    friction_r: float
    swap_r: float
    r: float

    @property
    def period(self) -> str:
        return "design" if self.entry_date < SPLIT_DATE else "held_out"

    def as_dict(self) -> dict[str, Any]:
        return {
            "candidate": self.candidate,
            "symbol": self.symbol,
            "direction": "LONG" if self.direction == LONG else "SHORT",
            "signalIndex": self.signal_index,
            "entryIndex": self.entry_index,
            "entryDate": self.entry_date.isoformat(),
            "entryPrice": self.entry_price,
            "entryFill": self.entry_fill,
            "stop": self.stop,
            "atr": self.atr,
            "risk": self.risk,
            "exitIndex": self.exit_index,
            "exitDate": self.exit_date.isoformat(),
            "exitPrice": self.exit_price,
            "exitFill": self.exit_fill,
            "exitReason": self.exit_reason,
            "barsHeld": self.bars_held,
            "grossR": self.gross_r,
            "frictionR": self.friction_r,
            "swapR": self.swap_r,
            "r": self.r,
            "period": self.period,
        }


# -- candidates -------------------------------------------------------------


class Candidate(Protocol):
    name: str
    stop_atr: float

    def target(self, index: int, position: int) -> int | None:
        """The position wanted after the CLOSE of bar `index`, or None for no change.

        Reads bars[:index+1] and nothing later; the fill is at the open of
        bar index+1. `position` is what is held at that close (LONG, FLAT
        or SHORT), after any stop that bar triggered.
        """


class DonchianBreakout:
    """C1 — Turtle System 2: a 55-bar breakout in, the 20-bar channel out.

    Long when the close exceeds the highest high of the PREVIOUS 55 bars,
    short when it falls below their lowest low. A long exits when the close
    falls below the previous 20-bar low (a short, above the 20-bar high).
    A close beyond the opposite 55-bar extreme is both an exit and an
    entry, so it reverses the position, as the two rules read together say.
    """

    name = "C1_donchian_55_20"
    stop_atr = 2.0
    entry_lookback = 55
    exit_lookback = 20

    def __init__(self, bars: Sequence[Candle]) -> None:
        self._high = [bar.high for bar in bars]
        self._low = [bar.low for bar in bars]
        self._close = [bar.close for bar in bars]

    def target(self, index: int, position: int) -> int | None:
        if index < self.entry_lookback:
            return None
        close = self._close[index]
        # "The previous 55 bars": index-55 .. index-1. Bar `index` is never
        # its own channel, or no close could ever exceed it.
        upper = max(self._high[index - self.entry_lookback : index])
        lower = min(self._low[index - self.entry_lookback : index])
        if position == FLAT:
            if close > upper:
                return LONG
            if close < lower:
                return SHORT
            return None
        exit_low = min(self._low[index - self.exit_lookback : index])
        exit_high = max(self._high[index - self.exit_lookback : index])
        if position == LONG:
            if close < lower:
                return SHORT
            if close < exit_low:
                return FLAT
            return None
        if close > upper:
            return LONG
        if close > exit_high:
            return FLAT
        return None


class TimeSeriesMomentum:
    """C2 — Moskowitz–Ooi–Pedersen: the sign of the 252-bar return, monthly.

    At each month's last bar: long if the 252-bar return is positive,
    short if negative. The position is held to the next month-end, which
    keeps it, flips it, or (after a stop) re-enters it. Between month-ends
    nothing is decided; a stopped position waits, flat, for the next one.

    Knowing that bar i is the last of its month uses the trading CALENDAR —
    whether the next session falls in a new month — which is known in
    advance in real time. No price after bar i is read.
    """

    name = "C2_tsmom_252"
    stop_atr = 3.0
    lookback = 252

    def __init__(self, bars: Sequence[Candle]) -> None:
        self._close = [bar.close for bar in bars]
        self._month = [(bar.timestamp.year, bar.timestamp.month) for bar in bars]

    def month_end(self, index: int) -> bool:
        return index + 1 < len(self._month) and self._month[index + 1] != self._month[index]

    def target(self, index: int, position: int) -> int | None:
        if index < self.lookback or not self.month_end(index):
            return None
        change = self._close[index] / self._close[index - self.lookback] - 1.0
        desired = LONG if change > 0 else SHORT if change < 0 else FLAT
        return None if desired == position else desired


class MovingAverageTrend:
    """C3 — the 50/200 moving-average trend.

    Enter on the cross: long when SMA(50) closes above SMA(200) having been
    at or below it on the previous bar, short on the reverse. The opposite
    cross exits and reverses. After a stop the rule waits, flat, for the
    next cross — "enter on the cross" — rather than re-entering a trend
    already in progress.
    """

    name = "C3_sma_50_200"
    stop_atr = 3.0
    fast_period = 50
    slow_period = 200

    def __init__(self, bars: Sequence[Candle]) -> None:
        closes = [bar.close for bar in bars]
        self._fast = simple_moving_average(closes, self.fast_period)
        self._slow = simple_moving_average(closes, self.slow_period)

    def target(self, index: int, position: int) -> int | None:
        # A cross needs both averages on this bar AND the previous one.
        if index < self.slow_period:
            return None
        fast, slow = self._fast[index], self._slow[index]
        prev_fast, prev_slow = self._fast[index - 1], self._slow[index - 1]
        assert fast is not None and slow is not None
        assert prev_fast is not None and prev_slow is not None
        if fast > slow and prev_fast <= prev_slow:
            desired = LONG
        elif fast < slow and prev_fast >= prev_slow:
            desired = SHORT
        else:
            return None
        return None if desired == position else desired


#: Exactly the three the pre-registration names. Not a registry to extend.
CANDIDATES: tuple[type, ...] = (DonchianBreakout, TimeSeriesMomentum, MovingAverageTrend)


def simple_moving_average(values: Sequence[float], period: int) -> list[float | None]:
    """out[i] is the mean of values[i-period+1 .. i]; None before that exists."""

    out: list[float | None] = []
    for index in range(len(values)):
        if index + 1 < period:
            out.append(None)
        else:
            out.append(math.fsum(values[index + 1 - period : index + 1]) / period)
    return out


# -- simulation -------------------------------------------------------------


@dataclass(slots=True)
class _Open:
    direction: int
    signal_index: int
    entry_index: int
    entry_price: float
    entry_fill: float
    stop: float
    atr: float
    risk: float


def simulate(
    candidate: Candidate,
    symbol: str,
    bars: Sequence[Candle],
    costs: Costs,
) -> list[Trade]:
    """Walk the bars forward once, in the order a live system would live them.

    Each bar is processed as four moments, in time order:

    1. its OPEN — a carried position whose stop the open gapped through is
       closed there, at the open;
    2. its OPEN — the action decided at the previous close is filled;
    3. intrabar — the stop, if the bar's range reached it;
    4. its CLOSE — the candidate decides, from bars[:i+1] only, what to do
       at the next open.

    A position still open after the last bar is closed at the last close,
    paying exit costs, and labelled END_OF_DATA — dropping it would quietly
    remove exactly the long-running trades trend following lives on.
    """

    if not bars:
        return []
    atr = atr_series(bars, ATR_PERIOD)
    cost_per_fill = costs.spread + costs.slippage
    trades: list[Trade] = []
    position: _Open | None = None
    pending: tuple[int, int] | None = None  # (target, signal index)

    def close(open_: _Open, index: int, price: float, reason: str) -> Trade:
        exit_fill = price - open_.direction * cost_per_fill
        bars_held = index - open_.entry_index
        swap = costs.swap_atr_per_bar * open_.atr * bars_held
        gross = open_.direction * (price - open_.entry_price)
        net = open_.direction * (exit_fill - open_.entry_fill) - costs.commission - swap
        friction = 2.0 * cost_per_fill + costs.commission
        return Trade(
            candidate=candidate.name,
            symbol=symbol,
            direction=open_.direction,
            signal_index=open_.signal_index,
            entry_index=open_.entry_index,
            entry_date=bars[open_.entry_index].timestamp.date(),
            entry_price=open_.entry_price,
            entry_fill=open_.entry_fill,
            stop=open_.stop,
            atr=open_.atr,
            risk=open_.risk,
            exit_index=index,
            exit_date=bars[index].timestamp.date(),
            exit_price=price,
            exit_fill=exit_fill,
            exit_reason=reason,
            bars_held=bars_held,
            gross_r=gross / open_.risk,
            friction_r=friction / open_.risk,
            swap_r=swap / open_.risk,
            r=net / open_.risk,
        )

    last = len(bars) - 1
    for index, bar in enumerate(bars):
        # 1. The open: a stop the market gapped through fills HERE, at the
        #    open — never at the stop price it never traded at.
        if position is not None and position.entry_index < index:
            gapped = (
                bar.open <= position.stop
                if position.direction == LONG
                else bar.open >= position.stop
            )
            if gapped:
                trades.append(close(position, index, bar.open, "STOP_GAP"))
                position = None

        # 2. The open: whatever the previous close decided.
        if pending is not None:
            target, signal_index = pending
            pending = None
            if position is not None and position.direction != target:
                trades.append(
                    close(position, index, bar.open, "SIGNAL_EXIT" if target == FLAT else "FLIP")
                )
                position = None
            if target != FLAT and position is None:
                atr_value = atr[signal_index]
                # A zero ATR leaves no risk unit to measure R in. Standing
                # aside is the only answer that does not invent one.
                if atr_value > 0:
                    risk = candidate.stop_atr * atr_value
                    position = _Open(
                        direction=target,
                        signal_index=signal_index,
                        entry_index=index,
                        entry_price=bar.open,
                        entry_fill=bar.open + target * cost_per_fill,
                        stop=bar.open - target * risk,
                        atr=atr_value,
                        risk=risk,
                    )

        # 3. Intrabar: the stop. It precedes anything the close could
        #    decide, which is why a bar that touches the stop and also
        #    closes through the exit resolves as the stop.
        if position is not None:
            touched = (
                bar.low <= position.stop
                if position.direction == LONG
                else bar.high >= position.stop
            )
            if touched:
                trades.append(close(position, index, position.stop, "STOP"))
                position = None

        # 4. The close: decide what happens at the NEXT open. On the last
        #    bar there is no next open to fill at, so nothing is decided.
        if index < last:
            current = position.direction if position is not None else FLAT
            target = candidate.target(index, current)
            if target is not None and target != current:
                pending = (target, index)

    if position is not None:
        trades.append(close(position, last, bars[last].close, "END_OF_DATA"))
    return trades


def run_candidates(symbol: str, bars: Sequence[Candle], costs: Costs) -> dict[str, list[Trade]]:
    """All three candidates on one instrument, each with its own position."""

    return {cls.name: simulate(cls(bars), symbol, bars, costs) for cls in CANDIDATES}


# -- judging --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Summary:
    n: int
    avg_r: float | None
    std: float | None
    t: float | None
    win_rate: float | None
    sum_r: float | None

    @classmethod
    def of(cls, rs: Sequence[float]) -> "Summary":
        n = len(rs)
        if n == 0:
            return cls(0, None, None, None, None, None)
        mean = math.fsum(rs) / n
        win_rate = sum(1 for r in rs if r > 0) / n
        total = math.fsum(rs)
        if n < 2:
            return cls(n, mean, None, None, win_rate, total)
        std = math.sqrt(math.fsum((r - mean) ** 2 for r in rs) / (n - 1))
        t = mean / (std / math.sqrt(n)) if std > 0 else None
        return cls(n, mean, std, t, win_rate, total)

    def as_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "avgR": self.avg_r,
            "std": self.std,
            "t": self.t,
            "winRate": self.win_rate,
            "sumR": self.sum_r,
        }


@dataclass(frozen=True, slots=True)
class CandidateVerdict:
    candidate: str
    all: Summary
    design: Summary
    held_out: Summary

    @property
    def held_out_positive(self) -> bool:
        return self.held_out.avg_r is not None and self.held_out.avg_r > 0

    @property
    def held_out_significant(self) -> bool:
        return self.held_out.t is not None and self.held_out.t > PASS_T

    @property
    def design_positive(self) -> bool:
        return self.design.avg_r is not None and self.design.avg_r > 0

    @property
    def passed(self) -> bool:
        return self.held_out_positive and self.held_out_significant and self.design_positive

    def as_dict(self) -> dict[str, Any]:
        return {
            "candidate": self.candidate,
            "all": self.all.as_dict(),
            "design": self.design.as_dict(),
            "heldOut": self.held_out.as_dict(),
            "heldOutPositive": self.held_out_positive,
            "heldOutSignificant": self.held_out_significant,
            "designPositive": self.design_positive,
            "passed": self.passed,
        }


@dataclass(frozen=True, slots=True)
class Verdict:
    candidates: tuple[CandidateVerdict, ...]
    #: The passing candidate with the highest DESIGN-period t, or None.
    chosen: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "candidates": [entry.as_dict() for entry in self.candidates],
            "chosen": self.chosen,
            "passT": PASS_T,
            "split": SPLIT_DATE.isoformat(),
        }


def judge(trades_by_candidate: Mapping[str, Sequence[Trade]]) -> Verdict:
    """Apply the pre-registered pass rule, exactly as written.

    A candidate passes only if, pooled across every instrument:
    held-out avgR > 0, held-out t > 2.39, and design avgR > 0. If more
    than one passes, the higher DESIGN-period t chooses. The held-out
    result is never used to choose between candidates — only to decide
    whether each one survived.
    """

    verdicts: list[CandidateVerdict] = []
    for name in sorted(trades_by_candidate):
        trades = trades_by_candidate[name]
        verdicts.append(
            CandidateVerdict(
                candidate=name,
                all=Summary.of([trade.r for trade in trades]),
                design=Summary.of([trade.r for trade in trades if trade.period == "design"]),
                held_out=Summary.of([trade.r for trade in trades if trade.period == "held_out"]),
            )
        )
    passing = [entry for entry in verdicts if entry.passed]
    chosen = None
    if passing:
        best = max(
            passing,
            key=lambda entry: entry.design.t if entry.design.t is not None else -math.inf,
        )
        chosen = best.candidate
    return Verdict(candidates=tuple(verdicts), chosen=chosen)
