"""The pre-registered trend-following research engine.

Every market here is built by hand so the right answer is known before
the code runs (project rule 10). Two constructions do the work:

* `daily(moves)`: each bar opens at the previous close and moves exactly
  `D` up or down, with a wick of `W` either side. Every true range is then
  `D + 2W`, so ATR(20) is exactly that, and every stop and every R below
  can be worked out on paper rather than by calling the code under test.
* a CONTROLLED calendar of twenty sessions a month, so month-ends sit at
  bars 19, 39, 59, ... and the monthly rule's decision points are known.

Binary fractions (0.125, 0.0625) are used wherever exact equality matters,
because they are exact in floating point; elsewhere results are compared
with a tolerance.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from bot.marketdata.candles import Candle
from bot.research.trend_following import (
    CANDIDATES,
    FLAT,
    LONG,
    PASS_T,
    SHORT,
    Costs,
    DonchianBreakout,
    MovingAverageTrend,
    TimeSeriesMomentum,
    Trade,
    half_spread_per_fill,
    judge,
    preregistered_costs,
    simple_moving_average,
    simulate,
    without_swap,
)

D = 0.0010
W = 0.0005
ATR = D + 2 * W  # 0.0020 by construction

#: Round numbers so every expected R can be checked by hand.
COSTS = Costs(spread=0.0001, slippage=0.00002, commission=0.00005, swap_atr_per_bar=0.01)
PER_FILL = COSTS.spread + COSTS.slippage


def _weekdays(count: int, start: date = date(2014, 1, 1)) -> list[datetime]:
    out: list[datetime] = []
    day = start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(datetime(day.year, day.month, day.day, tzinfo=timezone.utc))
        day += timedelta(days=1)
    return out


def _controlled_calendar(count: int) -> list[datetime]:
    """Twenty sessions per month: bar k is the last of its month iff k % 20 == 19."""

    out = []
    for k in range(count):
        month_index = k // 20
        out.append(
            datetime(2010 + month_index // 12, month_index % 12 + 1, k % 20 + 1, tzinfo=timezone.utc)
        )
    return out


def _bar(stamp: datetime, open_: float, high: float, low: float, close: float) -> Candle:
    return Candle(stamp, open_, high, low, close, 0.0, "D1")


def daily(
    moves: list[float],
    *,
    start_price: float = 1.1000,
    wick: float = W,
    stamps: list[datetime] | None = None,
) -> list[Candle]:
    stamps = stamps or _weekdays(len(moves))
    bars: list[Candle] = []
    price = start_price
    for stamp, move in zip(stamps, moves):
        open_, close = price, price + move
        bars.append(_bar(stamp, open_, max(open_, close) + wick, min(open_, close) - wick, close))
        price = close
    return bars


def _oscillation(count: int, step: float = D) -> list[float]:
    return [step if k % 2 == 0 else -step for k in range(count)]


def _replace(bars: list[Candle], index: int, *, open_: float, high: float, low: float, close: float) -> None:
    bars[index] = _bar(bars[index].timestamp, open_, high, low, close)


def _breakout_long() -> list[float]:
    """60 bars of range, 30 up, 11 down, 1 more.

    By hand: the range's highs are 1.1015 and lows 1.0995. Bar 61 closes at
    1.1020, the first close above every high of the previous 55 bars, so
    the entry fills at bar 62's open, 1.1020, with a stop 2 x 0.0020 below
    it at 1.0980. The run tops at 1.1300 (bar 89); the fall closes below
    the previous 20-bar low (1.1195, set by bars 80 and 99) first at bar
    100, at 1.1190, so the exit fills at bar 101's open, 1.1190. The
    range's 55-bar low, 1.0995, is never broken, so it is an exit, not a
    reversal.
    """

    return _oscillation(60) + [D] * 30 + [-D] * 11 + [-D]


# -- costs ----------------------------------------------------------------


def test_preregistered_costs_are_the_documented_table():
    eurusd = preregistered_costs("EURUSD")
    assert (eurusd.spread, eurusd.slippage, eurusd.commission) == pytest.approx((0.00008, 0.00003, 0.00007))
    usdjpy = preregistered_costs("usdjpy")
    assert (usdjpy.spread, usdjpy.slippage, usdjpy.commission) == pytest.approx((0.008, 0.003, 0.007))
    gold = preregistered_costs("XAUUSD")
    assert (gold.spread, gold.slippage, gold.commission) == pytest.approx((0.30, 0.10, 0.07))
    assert eurusd.swap_atr_per_bar == gold.swap_atr_per_bar == 0.01


@pytest.mark.parametrize("symbol", ["XAGUSD", "US30", "BTCUSD", "ETHUSD", "XAUEUR", ""])
def test_an_instrument_with_no_preregistered_cost_is_refused_not_guessed(symbol):
    with pytest.raises(ValueError, match="no pre-registered cost"):
        preregistered_costs(symbol)


def test_sensitivity_variants_change_one_thing_each():
    base = preregistered_costs("EURUSD")
    assert without_swap(base).swap_atr_per_bar == 0.0
    assert without_swap(base).spread == base.spread
    assert half_spread_per_fill(base).spread == pytest.approx(base.spread / 2)
    assert half_spread_per_fill(base).swap_atr_per_bar == base.swap_atr_per_bar


# -- C1: Donchian -----------------------------------------------------------


def test_a_donchian_breakout_enters_at_the_next_open_and_exits_on_the_channel():
    bars = daily(_breakout_long())
    trades = simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS)

    assert len(trades) == 1
    trade = trades[0]
    assert trade.direction == LONG
    assert (trade.signal_index, trade.entry_index, trade.exit_index) == (61, 62, 101)
    assert trade.entry_price == pytest.approx(1.1020)
    assert trade.entry_fill == pytest.approx(1.1020 + PER_FILL)
    assert trade.risk == pytest.approx(2 * ATR)
    assert trade.stop == pytest.approx(1.0980)
    assert trade.exit_reason == "SIGNAL_EXIT"
    assert trade.exit_price == pytest.approx(1.1190)
    assert trade.exit_fill == pytest.approx(1.1190 - PER_FILL)
    assert trade.bars_held == 39

    # By hand: 0.0170 of move on 0.0040 of risk, less two fills and the
    # commission (0.00029 = 0.0725R), less 39 rollovers at 1% of ATR
    # (0.00078 = 0.195R).
    assert trade.gross_r == pytest.approx(4.25)
    assert trade.friction_r == pytest.approx(0.0725)
    assert trade.swap_r == pytest.approx(0.195)
    assert trade.r == pytest.approx(4.25 - 0.0725 - 0.195)


def test_the_short_side_is_the_mirror_and_pays_the_same_swap():
    """Financing is charged in BOTH directions: a short is not paid to wait."""

    bars = daily([-move for move in _breakout_long()])
    trades = simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS)

    assert len(trades) == 1
    trade = trades[0]
    assert trade.direction == SHORT
    assert (trade.signal_index, trade.entry_index, trade.exit_index) == (61, 62, 101)
    # The mirror of the long: the range's lows are 1.0985, bar 61 closes at
    # 1.0980 below all of them, the fill is 1.0980 and the stop sits 0.0040
    # ABOVE it.
    assert trade.entry_price == pytest.approx(1.0980)
    assert trade.stop == pytest.approx(1.1020)
    assert trade.exit_price == pytest.approx(1.0810)
    assert trade.swap_r == pytest.approx(0.195)
    assert trade.r == pytest.approx(4.25 - 0.0725 - 0.195)


def test_a_stop_the_open_gaps_through_fills_at_the_open_not_the_stop():
    bars = daily(_breakout_long()[:64])
    # Bar 63 opens at 1.0950, well below the 1.0980 stop. The stop never
    # traded; the first price available was the open.
    _replace(bars, 63, open_=1.0950, high=1.0955, low=1.0935, close=1.0940)
    trades = simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS)

    assert len(trades) == 1
    trade = trades[0]
    assert trade.exit_reason == "STOP_GAP"
    assert trade.exit_index == 63
    assert trade.exit_price == pytest.approx(1.0950)
    # -0.0070 on 0.0040 of risk, then costs, then one rollover.
    assert trade.r == pytest.approx(-1.75 - 0.0725 - 0.005)
    assert trade.r < -1.0


def test_a_bar_that_touches_the_stop_and_closes_through_the_exit_resolves_as_the_stop():
    bars = daily(_breakout_long()[:64])
    # Bar 63 trades down through the 1.0980 stop AND closes below the
    # 20-bar low (1.0995). The close-based exit would have filled at the
    # next open; the stop fired first, intrabar.
    _replace(bars, 63, open_=1.1030, high=1.1035, low=1.0975, close=1.0990)
    trades = simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS)

    assert len(trades) == 1
    trade = trades[0]
    assert trade.exit_reason == "STOP"
    assert trade.exit_price == pytest.approx(1.0980)
    assert trade.r == pytest.approx(-1.0 - 0.0725 - 0.005)


def test_a_stop_on_the_entry_bar_pays_no_swap():
    bars = daily(_breakout_long()[:63])
    _replace(bars, 62, open_=1.1020, high=1.1025, low=1.0975, close=1.0990)
    trades = simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS)

    assert len(trades) == 1
    trade = trades[0]
    assert (trade.entry_index, trade.exit_index, trade.exit_reason) == (62, 62, "STOP")
    assert trade.bars_held == 0
    assert trade.swap_r == 0.0
    assert trade.r == pytest.approx(-1.0 - 0.0725)


def test_a_position_open_at_the_end_is_closed_at_the_last_close_not_dropped():
    """Dropping open trades would remove exactly the long trends this family lives on."""

    bars = daily(_breakout_long()[:71])
    trades = simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS)

    assert len(trades) == 1
    trade = trades[0]
    assert trade.exit_reason == "END_OF_DATA"
    assert trade.exit_index == 70
    assert trade.exit_price == pytest.approx(bars[70].close)
    assert trade.exit_fill == pytest.approx(bars[70].close - PER_FILL)
    assert trade.bars_held == 8


def test_a_signal_on_the_last_bar_is_not_filled_because_there_is_no_next_open():
    bars = daily(_breakout_long()[:62])  # bar 61 is the breakout, and the last bar
    assert simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS) == []


def test_a_close_beyond_the_opposite_55_bar_extreme_reverses_the_position():
    bars = daily(_breakout_long()[:65])
    # Bar 63 closes at 1.0990: below the 20-bar low AND below the 55-bar low
    # (both 1.0995), with its low (1.0985) still above the 1.0980 stop.
    _replace(bars, 63, open_=1.1030, high=1.1035, low=1.0985, close=1.0990)
    _replace(bars, 64, open_=1.0990, high=1.0995, low=1.0975, close=1.0980)
    trades = simulate(DonchianBreakout(bars), "EURUSD", bars, COSTS)

    assert [(t.direction, t.entry_index, t.exit_index, t.exit_reason) for t in trades] == [
        (LONG, 62, 64, "FLIP"),
        (SHORT, 64, 64, "END_OF_DATA"),
    ]
    short = trades[1]
    # ATR at bar 63: nineteen true ranges of 0.0020 and bar 63's 0.0050.
    atr_63 = (19 * 0.0020 + 0.0050) / 20
    assert short.atr == pytest.approx(atr_63)
    assert short.stop == pytest.approx(1.0990 + 2 * atr_63)


def test_no_new_position_is_added_while_one_is_open():
    bars = daily(_breakout_long())
    candidate = DonchianBreakout(bars)
    # Bars 62..89 keep making new 55-bar highs. Long already: no change.
    for index in range(62, 90):
        assert candidate.target(index, LONG) is None


# -- C2: time-series momentum ----------------------------------------------


def _levels(count: int, *, rebase: dict[int, float], start: float = 110.0) -> list[Candle]:
    """An exact 0.125 oscillation on the controlled calendar, re-based to a
    new level at the given bars. Closes alternate level+0.125 (even bars)
    and level (odd bars); every true range is 0.25 except at a re-base.
    """

    step, wick = 0.125, 0.0625
    bars: list[Candle] = []
    price = start
    for k, (stamp, move) in enumerate(zip(_controlled_calendar(count), _oscillation(count, step))):
        if k in rebase:
            price = rebase[k]
        open_, close = price, price + move
        bars.append(_bar(stamp, open_, max(open_, close) + wick, min(open_, close) - wick, close))
        price = close
    return bars


def _tsmom_flip_bars() -> list[Candle]:
    """A range at 110, a gap down to a range at 100, a step up to 100.5.

    Month-ends (controlled calendar) are bars 259, 279, 299. By hand:
    * 259: close 100.0 against close[7] = 110.0 -> negative -> SHORT,
      filled at bar 260's open, 100.0, stop 3 x 0.25 above at 100.75;
    * 279: close 100.0 against close[27] = 110.0 -> still negative -> hold;
    * 299: close 100.5 against close[47] = 100.0 -> positive -> reverse
      to LONG at bar 300's open, 100.5. The short's stop was never
      touched: the highest high after entry is 100.6875.
    """

    bars = _levels(306, rebase={40: 100.0, 280: 100.5})
    assert bars[259].close == 100.0 and bars[7].close == 110.0
    assert bars[299].close == 100.5 and bars[47].close == 100.0
    return bars


def test_month_end_is_read_from_the_calendar():
    bars = daily(_oscillation(45), stamps=_controlled_calendar(45))
    candidate = TimeSeriesMomentum(bars)
    assert [k for k in range(45) if candidate.month_end(k)] == [19, 39]
    # The last bar has no next session to fill at, so it is never a
    # decision point, whatever the calendar says.
    assert not candidate.month_end(44)


def test_momentum_holds_through_agreeing_month_ends_and_reverses_on_a_sign_change():
    bars = _tsmom_flip_bars()
    trades = simulate(TimeSeriesMomentum(bars), "EURUSD", bars, COSTS)

    assert [(t.direction, t.signal_index, t.entry_index, t.exit_index, t.exit_reason) for t in trades] == [
        (SHORT, 259, 260, 300, "FLIP"),
        (LONG, 299, 300, 305, "END_OF_DATA"),
    ]
    short = trades[0]
    assert short.entry_price == 100.0
    assert short.risk == pytest.approx(0.75)
    assert short.stop == pytest.approx(100.75)
    assert short.exit_price == 100.5
    assert short.gross_r == pytest.approx(-0.5 / 0.75)


def test_a_momentum_position_stopped_mid_month_waits_flat_for_the_next_month_end():
    bars = _levels(283, rebase={40: 100.0})
    # Bar 265 spikes to 101.0, through the 100.75 stop of the short opened at 260.
    _replace(bars, 265, open_=100.125, high=101.0, low=99.9375, close=100.0)

    trades = simulate(TimeSeriesMomentum(bars), "EURUSD", bars, COSTS)

    assert [(t.direction, t.entry_index, t.exit_index, t.exit_reason) for t in trades] == [
        (SHORT, 260, 265, "STOP"),
        (SHORT, 280, 282, "END_OF_DATA"),
    ]
    assert trades[0].exit_price == pytest.approx(100.75)
    assert trades[0].bars_held == 5
    # Nothing between the stop and the next month-end (bar 279).
    assert trades[1].signal_index == 279


# -- C3: moving-average trend ---------------------------------------------


def _ma_baseline(count: int) -> list[float]:
    """An exact oscillation: SMA(50) == SMA(200) == 100.0625 on every even-window bar."""

    return _oscillation(count, 0.125)


def test_the_moving_average_rule_enters_on_the_cross_at_the_next_open():
    """A flat baseline holds the two averages equal; the first bar that
    breaks the oscillation upward (bar 251) lifts the fast one above the
    slow one, which is the cross. By hand: fast 100.0675, slow 100.06375.
    """

    moves = _ma_baseline(251) + [0.125] * 5
    bars = daily(moves, start_price=100.0, wick=0.0625)
    candidate = MovingAverageTrend(bars)
    assert candidate._fast[250] == candidate._slow[250] == 100.0625
    assert candidate._fast[251] == pytest.approx(100.0675)
    assert candidate._slow[251] == pytest.approx(100.06375)

    trades = simulate(candidate, "EURUSD", bars, COSTS)
    assert len(trades) == 1
    assert (trades[0].direction, trades[0].signal_index, trades[0].entry_index) == (LONG, 251, 252)
    assert trades[0].entry_price == 100.25
    assert trades[0].risk == pytest.approx(3 * 0.25)


def test_the_moving_average_rule_does_not_join_a_trend_already_in_progress():
    """Above the slow average from the first bar it can be measured is not a cross."""

    bars = daily([D] * 320)
    assert simulate(MovingAverageTrend(bars), "EURUSD", bars, COSTS) == []


def test_after_a_stop_the_moving_average_rule_waits_for_the_next_cross():
    moves = _ma_baseline(251) + [0.125] * 40
    bars = daily(moves, start_price=100.0, wick=0.0625)
    # Long from bar 252 at 100.25, stop 99.5. Bar 273 opens at 99.0 (a gap
    # through the stop) and the very next bar is back where it was.
    previous = bars[272].close
    _replace(bars, 273, open_=99.0, high=previous, low=98.9375, close=previous)
    trades = simulate(MovingAverageTrend(bars), "EURUSD", bars, COSTS)

    assert [(t.direction, t.entry_index, t.exit_index, t.exit_reason) for t in trades] == [
        (LONG, 252, 273, "STOP_GAP"),
    ]
    # Still above the slow average afterwards, but that is not a new cross.
    candidate = MovingAverageTrend(bars)
    assert all(candidate._fast[k] > candidate._slow[k] for k in range(274, len(bars)))


def test_simple_moving_average_reads_only_the_past():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert simple_moving_average(values, 3) == [None, None, 2.0, 3.0, 4.0]


# -- no look-ahead ----------------------------------------------------------


def _segmented_market(count: int = 900) -> list[Candle]:
    """Trends of different lengths in both directions, so every candidate trades."""

    pattern = [(80, D), (120, -D), (40, 0), (150, D), (60, -D), (90, D), (200, -D), (160, D)]
    moves: list[float] = []
    for length, step in pattern:
        for k in range(length):
            moves.append(step if step else (D if k % 2 == 0 else -D))
    # Irregular moves so nothing lines up on a round number.
    moves = [move * (1.0 + 0.37 * ((k * 7919) % 11) / 11) for k, move in enumerate(moves)]
    return daily(moves[:count], start_price=1.3000)


def test_trend_candidates_on_bar_i_cannot_see_bar_i_plus_one():
    """Rule 4 for the research engine: cut the future off and nothing already decided changes.

    Every trade that had closed by the cut must be identical whether or not
    the later bars exist. If any candidate read a price after the bar it
    decided on, the truncated run would decide differently.
    """

    bars = _segmented_market()
    for cls in CANDIDATES:
        full = simulate(cls(bars), "EURUSD", bars, COSTS)
        assert len(full) >= 3, f"{cls.name} traded {len(full)} times; the test would prove nothing"
        for cut in (260, 333, 480, 615, 777):
            visible = bars[:cut]
            truncated = simulate(cls(visible), "EURUSD", visible, COSTS)
            closed = [t for t in truncated if t.exit_reason != "END_OF_DATA"]
            expected = [t for t in full if t.exit_index <= cut - 1]
            assert closed == expected, f"{cls.name} changed its past when bars after {cut - 1} were added"


# -- judging ----------------------------------------------------------------


def _trades(name: str, rs: list[float], entry: date) -> list[Trade]:
    return [
        Trade(
            candidate=name, symbol="EURUSD", direction=LONG, signal_index=0, entry_index=1,
            entry_date=entry, entry_price=1.0, entry_fill=1.0, stop=0.99, atr=0.005, risk=0.01,
            exit_index=2, exit_date=entry, exit_price=1.0, exit_fill=1.0, exit_reason="STOP",
            bars_held=1, gross_r=r, friction_r=0.0, swap_r=0.0, r=r,
        )
        for r in rs
    ]


DESIGN = date(2015, 6, 1)
HELD = date(2019, 6, 1)


def test_a_candidate_passes_only_with_all_three_conditions():
    strong = [0.5, 1.5] * 10  # mean 1.0, t ~ 8.7
    verdict = judge({"X": _trades("X", strong, DESIGN) + _trades("X", strong, HELD)})
    assert verdict.candidates[0].passed
    assert verdict.chosen == "X"


def test_a_positive_but_insignificant_held_out_result_fails():
    weak = [-1.0, 1.2] * 5  # mean 0.1, t ~ 0.3
    verdict = judge({"X": _trades("X", [0.5, 1.5] * 10, DESIGN) + _trades("X", weak, HELD)})
    entry = verdict.candidates[0]
    assert entry.held_out_positive and not entry.held_out_significant
    assert not entry.passed
    assert verdict.chosen is None


def test_t_must_exceed_the_bonferroni_threshold_not_two():
    # Constructed to land between 2.0 and 2.39.
    rs = [1.0, -0.6] * 30  # mean 0.2, std ~0.806, n 60 -> t ~ 1.92
    rs += [1.0] * 2         # by hand: mean 0.226, std 0.806, n 62 -> t 2.21
    entry = judge({"X": _trades("X", [0.5, 1.5] * 10, DESIGN) + _trades("X", rs, HELD)}).candidates[0]
    assert 2.0 < entry.held_out.t < PASS_T
    assert not entry.passed


def test_a_losing_design_period_fails_even_with_a_strong_held_out_one():
    verdict = judge({"X": _trades("X", [-0.5, 0.3] * 10, DESIGN) + _trades("X", [0.5, 1.5] * 10, HELD)})
    entry = verdict.candidates[0]
    assert entry.held_out_positive and entry.held_out_significant
    assert not entry.design_positive
    assert not entry.passed


def test_the_design_period_chooses_between_passers_never_the_held_out_one():
    # X: the stronger DESIGN t, the weaker held-out t. Y: the reverse.
    x = _trades("X", [0.9, 1.1] * 10, DESIGN) + _trades("X", [0.2, 1.8] * 10, HELD)
    y = _trades("Y", [0.1, 1.9] * 10, DESIGN) + _trades("Y", [0.95, 1.05] * 10, HELD)
    verdict = judge({"X": x, "Y": y})
    by_name = {entry.candidate: entry for entry in verdict.candidates}
    assert by_name["X"].passed and by_name["Y"].passed
    assert by_name["Y"].held_out.t > by_name["X"].held_out.t
    assert by_name["X"].design.t > by_name["Y"].design.t
    assert verdict.chosen == "X"


def test_the_split_is_by_entry_date_and_2017_01_01_is_held_out():
    trades = _trades("X", [1.0], date(2016, 12, 31)) + _trades("X", [2.0], date(2017, 1, 1))
    entry = judge({"X": trades}).candidates[0]
    assert (entry.design.n, entry.held_out.n) == (1, 1)
    assert entry.design.avg_r == 1.0 and entry.held_out.avg_r == 2.0


def test_no_trades_is_reported_as_no_evidence_not_as_zero():
    entry = judge({"X": []}).candidates[0]
    assert entry.held_out.n == 0
    assert entry.held_out.avg_r is None and entry.held_out.t is None
    assert not entry.passed
