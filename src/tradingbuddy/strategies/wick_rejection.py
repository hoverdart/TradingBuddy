"""H2 completed five-minute wick rejection and wick-low stop."""

from datetime import datetime
from decimal import Decimal
from statistics import median

from buddycore.contracts import Bar
from tradingbuddy.features import (
    FIVE_MINUTES,
    MINUTE,
    complete_minutes,
    five_minute_candle,
    session_vwap,
)
from tradingbuddy.strategies.entry_rule_trace import EntryRuleTrace, rule_result


def wick_geometry_matches(candle: Bar) -> bool:
    span = candle.high - candle.low
    body = abs(candle.close - candle.open)
    wick = min(candle.open, candle.close) - candle.low
    return (
        span > 0
        and wick >= 2 * body
        and 5 * wick >= 3 * span
        and 3 * (candle.high - candle.close) <= span
    )


def wick_rejection_stop(
    minutes: dict[datetime, Bar],
    *,
    session_open: datetime,
    as_of: datetime,
    trace: EntryRuleTrace | None = None,
) -> Decimal | None:
    elapsed = as_of - session_open
    if elapsed < 7 * FIVE_MINUTES:
        return rule_result(trace, "wick_warmup_incomplete", required_minutes=35)
    if elapsed % FIVE_MINUTES:
        return rule_result(trace, "not_a_five_minute_close")
    history = complete_minutes(minutes, session_open, elapsed // MINUTE)
    if history is None:
        return rule_result(trace, "wick_history_missing_minute")
    candles = []
    for back in range(7, 0, -1):
        candle = five_minute_candle(minutes, as_of - back * FIVE_MINUTES)
        if candle is None:
            return rule_result(trace, "wick_candle_missing_minute")
        candles.append(candle)
    *prior, candidate = candles
    vwap = session_vwap(history)
    span = candidate.high - candidate.low
    if vwap is None:
        return rule_result(trace, "session_vwap_unavailable")
    if not wick_geometry_matches(candidate):
        return rule_result(
            trace,
            "wick_geometry_not_met",
            candle_open=candidate.open,
            candle_high=candidate.high,
            candle_low=candidate.low,
            candle_close=candidate.close,
        )
    if candidate.low > vwap:
        return rule_result(
            trace, "wick_low_above_vwap", candle_low=candidate.low, session_vwap=vwap
        )
    prior_median = median(bar.high - bar.low for bar in prior)
    if span < prior_median:
        return rule_result(
            trace, "wick_range_below_median", candle_range=span, prior_median_range=prior_median
        )
    if candidate.low <= Decimal("0.01"):
        return rule_result(trace, "wick_stop_below_tick", candle_low=candidate.low)
    return rule_result(
        trace,
        "wick_rejection_met",
        candidate.low - Decimal("0.01"),
        candle_low=candidate.low,
        session_vwap=vwap,
        candle_range=span,
        prior_median_range=prior_median,
    )
