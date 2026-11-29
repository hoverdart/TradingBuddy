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
    body = abs(candidate.close - candidate.open)
    wick = min(candidate.open, candidate.close) - candidate.low
    if (
        vwap is None
        or span <= 0
        or wick < 2 * body
        or 5 * wick < 3 * span
        or 3 * (candidate.high - candidate.close) > span
        or candidate.low > vwap
        or span < median(bar.high - bar.low for bar in prior)
        or candidate.low <= Decimal("0.01")
    ):
        return None
    return candidate.low - Decimal("0.01")
