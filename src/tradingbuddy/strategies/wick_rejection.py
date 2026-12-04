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
    minutes: dict[datetime, Bar], *, session_open: datetime, as_of: datetime
) -> Decimal | None:
    elapsed = as_of - session_open
    if elapsed < 7 * FIVE_MINUTES or elapsed % FIVE_MINUTES:
        return None
    history = complete_minutes(minutes, session_open, elapsed // MINUTE)
    if history is None:
        return None
    candles = []
    for back in range(7, 0, -1):
        candle = five_minute_candle(minutes, as_of - back * FIVE_MINUTES)
        if candle is None:
            return None
        candles.append(candle)
    *prior, candidate = candles
    vwap = session_vwap(history)
    span = candidate.high - candidate.low
    if (
        vwap is None
        or not wick_geometry_matches(candidate)
        or candidate.low > vwap
        or span < median(bar.high - bar.low for bar in prior)
        or candidate.low <= Decimal("0.01")
    ):
        return None
    return candidate.low - Decimal("0.01")
