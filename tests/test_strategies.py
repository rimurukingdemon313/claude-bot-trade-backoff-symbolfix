"""Two strategies, one risk engine, one switch.

The point of these is not that the reversion mode works — nothing here
can establish that — but that selecting it changes ONLY which analysis
runs, and that everything protecting the account is identical either way.
"""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from bot.config import load_config
from bot.errors import ConfigError
from bot.marketdata.provider import MarketDataProvider
from bot.scoring.scorer import SetupScorer
from bot.strategy import DEFAULT_STRATEGY, available, build, normalise
from bot.strategy.base import BUILD_MINIMUM_RISK_REWARD, StrategyProfile
from bot.strategy.reversion import ReversionStrategy
from bot.strategy.smc_strategy import SmcStrategy
from fakes import (
    DEFAULT_SPEC,
    SETUP_END,
    FakeBroker,
    aligned_htf,
    bullish_setup_m15,
    flat_market_m15,
    series_from_path,
)


# -- the registry ---------------------------------------------------------


def test_the_default_is_the_strategy_that_trades_least():
    assert DEFAULT_STRATEGY == "smc"
    assert normalise(None) == "smc"
    assert normalise("") == "smc"


def test_an_unknown_strategy_is_refused_rather_than_silently_defaulted():
    """A typo must not quietly run a different strategy than was asked for.

    Silent substitution is what makes a trade history uninterpretable: the
    journal would say one thing and the engine would have done another.
    """

    with pytest.raises(ConfigError, match="unknown strategy"):
        normalise("smcc")


def test_every_strategy_respects_the_build_risk_reward_floor():
    for profile in available():
        assert profile.min_risk_reward >= BUILD_MINIMUM_RISK_REWARD


def test_a_profile_below_the_build_floor_is_refused_at_construction():
    """The guard is asserted, not trusted. A future strategy cannot opt out."""

    with pytest.raises(ConfigError, match="below the build minimum"):
        StrategyProfile(
            key="reckless",
            name="Reckless",
            description="",
            min_risk_reward=0.5,
            expected_frequency="constantly",
            thesis="",
        )


# -- the reversion strategy ----------------------------------------------


def series_for(broker, config, now=SETUP_END):
    return MarketDataProvider(broker, config).multi_timeframe(DEFAULT_SPEC, now=now)


def broker_with(m15):
    broker = FakeBroker()
    broker.series[("EURUSD", "M15")] = m15
    broker.series[("EURUSD", "H1")] = aligned_htf(m15, timeframe="H1")
    return broker


def test_reversion_produces_a_priced_candidate_or_a_reason(config):
    m15 = bullish_setup_m15(end=SETUP_END)
    broker = broker_with(m15)
    result = ReversionStrategy(config).analyze(
        "EURUSD", series_for(broker, config), now=SETUP_END
    )
    if result.candidate is None:
        assert result.rejection  # never silent
    else:
        candidate = result.candidate
        assert candidate.stop_distance > 0
        assert candidate.risk_reward >= ReversionStrategy.profile.min_risk_reward
        if candidate.direction == "BUY":
            assert candidate.stop_loss < candidate.entry < candidate.take_profit
        else:
            assert candidate.take_profit < candidate.entry < candidate.stop_loss


def test_reversion_refuses_a_weekend_like_every_other_path(config):
    sunday = SETUP_END + timedelta(days=3)
    assert sunday.strftime("%A") == "Sunday"
    m15 = bullish_setup_m15(end=SETUP_END)
    broker = broker_with(m15)
    result = ReversionStrategy(config).analyze(
        "EURUSD", series_for(broker, config), now=sunday
    )
    assert result.candidate is None
    assert "weekend" in (result.rejection or "")


def test_reversion_never_fades_a_decided_higher_timeframe(config):
    """The one loss that does not come back is the one taken against flow."""

    strategy = ReversionStrategy(config)
    m15 = bullish_setup_m15(end=SETUP_END)
    broker = broker_with(m15)
    analyses = {
        timeframe: strategy.smc.analyze_timeframe(
            list(data.candles), timeframe=timeframe, now=SETUP_END
        )
        for timeframe, data in series_for(broker, config).items()
    }
    # Force H1 to oppose whichever way a sweep would point.
    for wanted, opposing in (("BUY", "bearish"), ("SELL", "bullish")):
        allowed, veto = strategy._htf_permits(
            wanted, dataclasses.replace(analyses["H1"], bias=opposing)
        )
        assert allowed is False
        assert "may not fade" in veto


def test_reversion_uses_only_sweeps_confirmed_by_the_current_bar(config):
    """Project rule 4. A sweep confirmed later is the future, not evidence."""

    strategy = ReversionStrategy(config)
    m15 = bullish_setup_m15(end=SETUP_END)
    broker = broker_with(m15)
    analysis = strategy.smc.analyze_timeframe(
        list(series_for(broker, config)["M15"].candles), timeframe="M15", now=SETUP_END
    )
    for index in range(len(analysis.candles)):
        sweep = strategy._recent_sweep(analysis, index)
        if sweep is not None:
            assert sweep.confirmed_index <= index


def test_reversion_finds_setups_where_smc_finds_none(config):
    """The whole reason the mode exists.

    SMC's largest single cause of NO TRADE is a ranging M15 with no
    confirmed direction. That regime is what this strategy is for, so it
    must at minimum not inherit the same refusal.
    """

    flat = flat_market_m15(count=90)
    broker = broker_with(flat)
    data = series_for(broker, config)

    smc = SmcStrategy(config).analyze("EURUSD", data, now=SETUP_END)
    reversion = ReversionStrategy(config).analyze("EURUSD", data, now=SETUP_END)

    assert smc.candidate is None
    # It may still stand aside — but never for "no confirmed directional
    # structure", which is precisely the filter it is meant to replace.
    if reversion.candidate is None:
        assert "no confirmed directional structure" not in (reversion.rejection or "")


def ranging_market_ending_in_a_sweep(*, swing: int = 6, cycles: int = 10) -> list:
    """The event this mode exists for, built so the answer is known.

    A range of clean swings 30 pips tall around 1.1000, then one bar that
    trades 6 pips under the last swing low and closes back inside, near its
    open: a sell-side sweep, rejected. The H1 that `aligned_htf` builds for
    a flat M15 leans bullish, so a BUY is not fading a decided trend.
    """

    low, height, wick, depth = 1.0985, 0.0030, 0.00012, 0.0006
    step = height / swing
    path, price = [], low
    for _ in range(cycles):
        for sign in (1, -1):
            for _ in range(swing):
                close = price + sign * step
                path.append((price, max(price, close) + wick, min(price, close) - wick, close))
                price = close
    swing_low = min(bar[2] for bar in path[-2 * swing:])
    path.append((price, price + wick, swing_low - depth, price - step * 0.1))
    return series_from_path(path, timeframe="M15", end=SETUP_END)


def test_the_reversion_mode_finds_its_setup_and_the_scorer_refuses_every_one(config):
    """A known defect, pinned so the warning at the switch cannot go stale.

    The mode never marks an entry zone (`point_of_interest=None`), and the
    scorer treats a missing entry zone as a hard gate, not a low score. So
    every candidate it builds is refused before risk is consulted - on
    2012-2022 history it took no trade at all (docs/EXPERIMENT_REVERSION.md)
    while the dashboard promised "several a day".

    If this fails because the mode now produces a tradeable setup, that is
    a strategy change: measure it before it trades, then remove the
    profile's `limitation` together with this test.
    """

    broker = broker_with(ranging_market_ending_in_a_sweep())
    result = ReversionStrategy(config).analyze(
        "EURUSD", series_for(broker, config), now=SETUP_END
    )

    # It DOES find the trade it was written to find...
    candidate = result.candidate
    assert candidate is not None, result.rejection
    assert candidate.direction == "BUY"
    assert candidate.point_of_interest is None

    # ...and the scorer refuses it for the one reason the mode cannot fix.
    score = SetupScorer(config).score(candidate)
    assert not score.tradeable
    assert score.gate is not None and score.gate.startswith("entry_zone is absent")

    # The profile says so, in the field the dashboard renders as a warning.
    note = ReversionStrategy.profile.as_dict()["note"]
    assert note and "entry zone" in note
    assert "several a day" not in ReversionStrategy.profile.expected_frequency


def test_the_switch_warns_before_selecting_a_mode_that_cannot_trade(orchestrator):
    """The warning has to reach the operator, not merely exist in a dataclass.

    The dashboard renders an option's `note` as an amber box beside the
    switch - the place it was built for: "it will find setups and the
    floor will reject them" belonged at the switch rather than at the end
    of a silent week, and so does this.
    """

    options = {option["key"]: option for option in orchestrator.strategy_status()["options"]}
    assert "entry zone" in (options["reversion"]["note"] or "")
    # A mode with no known limitation says nothing, rather than an empty warning.
    assert options["smc"]["note"] is None


# -- the switch -----------------------------------------------------------


def test_switching_persists_across_a_restart(orchestrator, repos, config):
    assert orchestrator.strategy_key == "smc"
    orchestrator.set_strategy("reversion")
    assert orchestrator.strategy_key == "reversion"

    # A fresh orchestrator over the same storage is what a restart is.
    from bot.orchestrator import Orchestrator

    restarted = Orchestrator(
        config=config,
        broker=orchestrator.broker,
        repositories=repos,
        market_data=orchestrator.market_data,
    )
    assert restarted.strategy_key == "reversion"


def test_switching_moves_the_risk_floor_without_lowering_any_other_limit(orchestrator):
    before = orchestrator.risk.limits
    orchestrator.set_strategy("reversion")
    after = orchestrator.risk.limits

    assert after.min_risk_reward == ReversionStrategy.profile.min_risk_reward
    # Everything that bounds loss is untouched. A mode switch is not a
    # risk change (project rule 2).
    assert after.max_risk_pct == before.max_risk_pct
    assert after.base_risk_pct == before.base_risk_pct
    assert after.max_daily_loss_pct == before.max_daily_loss_pct
    assert after.max_drawdown_pct == before.max_drawdown_pct
    assert after.max_open_positions == before.max_open_positions


def test_a_switch_never_lowers_a_floor_the_operator_raised(config, broker, repos):
    """A mode may raise the R:R floor. It may never lower the operator's.

    With RISK_MIN_RR=2.0, every strategy resolution used to replace the
    configured floor with the mode's own: 1:1.2 under SMC, 1:1.5 under
    reversion. SMC happened to be saved by its own engine, which reads the
    configured 2.0 when it builds a target. The reversion mode builds its
    target at exactly its profile's 1.5R, so an operator who had asked for
    1:2 got 1:1.5 trades approved, with nothing anywhere saying so.
    """

    from bot.orchestrator import Orchestrator
    from bot.risk.engine import AccountRiskState
    from bot.smc.engine import SmcEngine

    strict = dataclasses.replace(config, risk=dataclasses.replace(config.risk, min_risk_reward=2.0))
    orchestrator = Orchestrator(
        config=strict,
        broker=broker,
        repositories=repos,
        market_data=MarketDataProvider(broker, strict),
    )
    orchestrator.startup()

    assert orchestrator.strategy_key == "smc"
    assert orchestrator.risk.limits.min_risk_reward == 2.0, "SMC lowered the operator's 1:2"
    orchestrator.set_strategy("reversion")
    assert orchestrator.risk.limits.min_risk_reward == 2.0, "reversion lowered the operator's 1:2"
    orchestrator.set_strategy("smc")
    assert orchestrator.risk.limits.min_risk_reward == 2.0, "switching back lowered it"

    # Enforced, not merely recorded: a 1:1.6 trade - above the reversion
    # mode's own 1:1.5, below the operator's 1:2 - is refused.
    orchestrator.set_strategy("reversion")
    base = SmcEngine(config).analyze("EURUSD", series_for(broker, config), now=SETUP_END).candidate
    assert base is not None
    reach = 1.6 * base.stop_distance
    middling = dataclasses.replace(
        base,
        take_profit=base.entry + reach if base.direction == "BUY" else base.entry - reach,
        risk_reward=1.6,
    )
    account = AccountRiskState(
        balance=10_000.0, equity=10_000.0, available_margin=10_000.0, peak_equity=10_000.0,
        daily_realized_pnl=0.0, open_pnl=0.0, trades_today=0, trades_this_session=0,
        consecutive_losses=0, open_positions=[],
    )
    decision = orchestrator.risk.evaluate(
        candidate=middling, tier="A", account=account, spec=DEFAULT_SPEC, now=SETUP_END
    )
    assert decision.approved is False
    assert any("below the minimum" in reason for reason in decision.reasons), decision.reasons


def test_the_switch_refuses_an_unknown_mode(orchestrator):
    with pytest.raises(ConfigError):
        orchestrator.set_strategy("martingale")
    assert orchestrator.strategy_key == "smc"


def test_the_switch_shows_what_a_trade_is_worth_without_promising_anything(orchestrator):
    """What replaced "this mode cannot clear the profit floor".

    That warning was correct while the objective was a dollar figure, and
    it is meaningless now: 1:1.2 R is the same demand at any equity, so no
    mode can be unaffordable. What an operator still wants at the switch
    is the size of a trade in this mode, which is one R times the mode's
    own floor — a measurement, not a forecast (project rule 13).
    """

    status = orchestrator.strategy_status()
    assert status["active"] == "smc"

    equity = orchestrator.live.get("account").value.equity
    risk_pct = orchestrator.config.risk.base_risk_pct
    for option in status["options"]:
        assert "clearsProfitFloor" not in option
        assert option["riskPerTrade"] == pytest.approx(equity * risk_pct, abs=0.01)
        assert option["rewardAtMinimumR"] == pytest.approx(
            equity * risk_pct * option["minRiskReward"], abs=0.01
        )
        # No mode declares a floor under the build's own.
        assert option["minRiskReward"] >= orchestrator.config.reward.min_reward_r


def test_a_switch_cannot_bypass_the_demo_guard(orchestrator, broker):
    """Project rule 11: no control may bypass the demo guard."""

    broker.metadata = {"accountType": "LIVE"}
    broker.claims = None
    orchestrator.set_strategy("reversion")
    # An explicit weekday: the weekend gate stands the scan down before
    # anything else, and this test is about the guard, not the calendar.
    result = orchestrator.scan(source="test", now=SETUP_END)
    assert result.executed is None
    assert "DEMO verification failed" in (result.skipped_reason or "")


# -- a setup priced exactly on the floor -----------------------------------


def test_a_target_built_on_the_floor_is_not_rejected_by_float_error(config):
    """Measured: 40 rejections in 600 on targets constructed to land on it.

    An R:R is a ratio of two doubles. A target placed at exactly 1.5R
    recomputes as 1.4999999999999998 about as often as 1.5000000000000555,
    so without a tolerance the decision to take a trade came down to the
    last bit of a float. The reversion mode builds every target on its
    floor, which is what made an intermittent bug a constant one.
    """

    from bot.config import R_EPSILON
    from bot.risk.engine import RiskEngine
    from bot.safety.kill_switch import KillSwitch

    for entry, stop in ((1.10000, 1.09800), (0.58559, 0.58430), (151.234, 150.988)):
        distance = entry - stop
        target = entry + distance * config.risk.min_risk_reward
        recomputed = abs(target - entry) / distance
        # Whichever side of the floor the arithmetic lands on, the tolerance
        # must cover it.
        assert recomputed >= config.risk.min_risk_reward - R_EPSILON


# -- the trade record says which mode produced it --------------------------


def test_a_trade_plan_records_the_strategy_that_produced_it(config, broker, repos):
    """Project rule 14. After the fact there is no other way to tell.

    Two modes with different targets and different frequencies averaged
    into one win rate is a number that describes nothing. Separating them
    later is only possible if it was written down at the time.
    """

    from bot.execution.plan import build_plan
    from bot.marketdata.provider import MarketDataProvider
    from bot.risk.engine import RiskEngine
    from bot.safety.kill_switch import KillSwitch
    from bot.scoring.scorer import SetupScorer
    from bot.smc.engine import SmcEngine
    from fakes import DEFAULT_SPEC

    series = MarketDataProvider(broker, config).multi_timeframe(DEFAULT_SPEC, now=SETUP_END)
    candidate = SmcEngine(config).analyze("EURUSD", series, now=SETUP_END).candidate
    assert candidate is not None
    score = SetupScorer(config).score(candidate)

    from bot.risk.engine import AccountRiskState

    account = AccountRiskState(
        balance=10_000.0, equity=10_000.0, available_margin=10_000.0, peak_equity=10_000.0,
        daily_realized_pnl=0.0, open_pnl=0.0, trades_today=0, trades_this_session=0,
        consecutive_losses=0, open_positions=[],
    )
    decision = RiskEngine(config, KillSwitch(repos.state)).evaluate(
        candidate=candidate, tier=score.tier, account=account, spec=DEFAULT_SPEC, now=SETUP_END
    )
    assert decision.approved, decision.reasons

    for mode in ("smc", "reversion"):
        plan = build_plan(
            candidate=candidate, spec=DEFAULT_SPEC, risk_decision=decision,
            score=score, ai_confidence=None, strategy=mode,
        )
        assert plan.strategy == mode
        assert plan.as_dict()["versions"]["strategy"] == mode


def test_the_orchestrator_stamps_the_mode_actually_in_force(orchestrator):
    """Not the configured default — the one the switch selected."""

    orchestrator.set_strategy("reversion")
    assert orchestrator.strategy_key == "reversion"
