"""Session policy for the offline minute-bar strategies."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from buddycore.contracts import Bar, Fill, MarketObservation, utc
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes
from tradingbuddy.strategies.entry_rule_trace import EntryRuleTrace, rule_result
from tradingbuddy.strategies.opening_range import opening_range_stop
from tradingbuddy.strategies.wick_rejection import wick_rejection_stop

EASTERN = ZoneInfo("America/New_York")
TIMED_FLATTEN_LEAD = 7 * MINUTE
HYPOTHESES = {"H1": opening_range_stop, "H2": wick_rejection_stop}
Hypothesis = Literal["H1", "H2", "H3"]
ExitReason = Literal["stop", "horizon", "flatten"]
PositionExitReason = ExitReason | Literal["protective_exit"]


@dataclass(frozen=True)
class ExitDecision:
    reason: PositionExitReason
    stop_observation: MarketObservation | None = None


def entry_stop(
    hypothesis: Hypothesis,
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    as_of: datetime,
) -> Decimal | None:
    opening, closing, cutoff = map(utc, (session_open, session_close, as_of))
    if not entry_minute(opening, closing, cutoff):
        return None
    minutes = visible_minutes(observations, as_of=cutoff, session_open=opening)
    return strategy_stop(hypothesis, minutes, opening=opening, cutoff=cutoff)


def entry_minute(opening: datetime, closing: datetime, cutoff: datetime) -> bool:
    local_time = cutoff.astimezone(EASTERN).time()
    return (
        closing.astimezone(EASTERN).time() == time(16)
        and time(10) <= local_time < time(15, 30)
        and (cutoff - opening) % MINUTE == timedelta(0)
    )


def strategy_stop(
    hypothesis: Hypothesis,
    minutes: dict[datetime, Bar],
    *,
    opening: datetime,
    cutoff: datetime,
    trace: EntryRuleTrace | None = None,
) -> Decimal | None:
    current = minutes.get(cutoff - MINUTE)
    if current is None or current.volume <= 0:
        reason = "current_minute_unavailable" if current is None else "current_minute_has_no_volume"
        return rule_result(trace, reason)
    if hypothesis == "H3":
        history = trend_history(minutes, opening=opening, cutoff=cutoff, trace=trace)
        if not history:
            return None
        first = sum(bar.close for bar in history[:30])
        second = sum(bar.close for bar in history[30:])
        met = second > first
        return rule_result(
            trace,
            "first_hour_trend_met" if met else "first_hour_trend_not_met",
            trend_stop(history[-1]) if met else None,
            first_half_close_sum=first,
            second_half_close_sum=second,
        )
    return HYPOTHESES[hypothesis](minutes, session_open=opening, as_of=cutoff, trace=trace)


def trend_history(
    minutes: dict[datetime, Bar],
    *,
    opening: datetime,
    cutoff: datetime,
    trace: EntryRuleTrace | None = None,
) -> list[Bar] | None:
    if cutoff.astimezone(EASTERN).time() != time(10, 30) or cutoff - opening != 60 * MINUTE:
        rule_result(trace, "not_the_first_hour_cutoff")
        return None
    history = complete_minutes(minutes, opening, 60)
    if history is None:
        rule_result(trace, "first_hour_missing_minute")
        return None
    if not all(bar.volume for bar in history):
        rule_result(trace, "first_hour_has_zero_volume_minute")
        return None
    return history


def trend_stop(bar: Bar) -> Decimal:
    return bar.close * Decimal("0.9975")


def execution_minute(available_at: datetime, *, additional_delay: timedelta) -> datetime:
    if additional_delay < timedelta(0):
        raise ValueError("execution delay must be nonnegative")
    eligible = utc(available_at) + additional_delay
    return eligible.replace(second=0, microsecond=0) + MINUTE


def evaluate_exit(
    entry: Fill,
    stop_price: Decimal,
    observation: MarketObservation | None,
    *,
    as_of: datetime,
    session_close: datetime,
    horizon_minutes: int = 20,
    late_observations: Iterable[MarketObservation] = (),
) -> ExitDecision | None:
    cutoff, closing = map(utc, (as_of, session_close))
    if cutoff < entry.available_at:
        return None
    for candidate in (observation, *late_observations):
        if candidate is None or candidate.available_at > cutoff:
            continue
        bar = candidate.bar
        if (
            bar is not None
            and candidate.symbol == entry.symbol
            and candidate.session_date == entry.session_date
            and bar.end - bar.start == MINUTE
            and entry.available_at <= bar.start
            and bar.end <= candidate.available_at
            and bar.low <= stop_price
        ):
            return ExitDecision("stop", candidate)
    if cutoff >= entry.available_at + horizon_minutes * MINUTE:
        return ExitDecision("horizon")
    if cutoff >= closing - TIMED_FLATTEN_LEAD:
        return ExitDecision("flatten")
    return None


def position_exit(
    entry: Fill,
    stop_price: Decimal,
    observation: MarketObservation | None,
    *,
    as_of: datetime,
    session_close: datetime,
    horizon_minutes: int,
    hold_until_flatten: bool,
    halted: bool,
    late_observations: Iterable[MarketObservation] = (),
) -> ExitDecision | None:
    if halted:
        return ExitDecision("protective_exit")
    if hold_until_flatten:
        return ExitDecision("flatten") if as_of >= session_close - TIMED_FLATTEN_LEAD else None
    return evaluate_exit(
        entry,
        stop_price,
        observation,
        as_of=as_of,
        session_close=session_close,
        horizon_minutes=horizon_minutes,
        late_observations=late_observations,
    )


def exit_reason(
    entry: Fill,
    stop_price: Decimal,
    observation: MarketObservation | None,
    *,
    as_of: datetime,
    session_close: datetime,
    horizon_minutes: int = 20,
    late_observations: Iterable[MarketObservation] = (),
) -> PositionExitReason | None:
    decision = evaluate_exit(
        entry,
        stop_price,
        observation,
        as_of=as_of,
        session_close=session_close,
        horizon_minutes=horizon_minutes,
        late_observations=late_observations,
    )
    return decision.reason if decision is not None else None
