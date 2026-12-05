"""Compare two trailing reference clocks for one completed synthetic bar pair."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from buddycore.contracts import MarketObservation, utc
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes
from tradingbuddy.strategies.opening_range import opening_range_stop

EASTERN = ZoneInfo("America/New_York")
H1_OPENING_MINUTES = 30
State = Literal["warmup", "awaiting_close", "missing_minute", "compared"]


@dataclass(frozen=True)
class TrailingReference:
    average: Decimal
    available_at: datetime


@dataclass(frozen=True)
class OpeningRangeCrossing:
    high: Decimal
    available_at: datetime
    crossed: bool


@dataclass(frozen=True)
class TrailingCrossing:
    status: State
    candidate_end: datetime
    missing_start: datetime | None = None
    available_at: datetime | None = None
    frozen_reference: TrailingReference | None = None
    rolling_reference: TrailingReference | None = None
    frozen_crossed: bool | None = None
    rolling_crossed: bool | None = None
    opening_range: OpeningRangeCrossing | None = None


def compare_trailing_crossing(
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    candidate_start: datetime,
    as_of: datetime,
    lookback_minutes: int,
    with_opening_range: bool = False,
) -> TrailingCrossing:
    """Compare trailing references and optionally H1 on the same completed closes."""
    opening, closing, candidate, cutoff = map(
        utc, (session_open, session_close, candidate_start, as_of)
    )
    candidate_end = candidate + MINUTE
    day = opening.astimezone(EASTERN).date()
    if (
        lookback_minutes < 1
        or not opening <= candidate < candidate_end <= closing
        or closing.astimezone(EASTERN).date() != day
        or cutoff < opening
        or opening.second
        or opening.microsecond
        or (closing - opening) % MINUTE
        or (candidate - opening) % MINUTE
    ):
        raise ValueError("Expected a positive lookback and a candidate in a whole-minute session")
    opening_end = opening + H1_OPENING_MINUTES * MINUTE
    if (candidate - opening) // MINUTE <= lookback_minutes or (
        with_opening_range and candidate < opening_end
    ):
        return TrailingCrossing("warmup", candidate_end)
    if cutoff < candidate_end:
        return TrailingCrossing("awaiting_close", candidate_end)

    first_start = candidate - (lookback_minutes + 1) * MINUTE
    available = [
        item
        for item in observations
        if item.bar is not None
        and (
            first_start <= item.bar.start <= candidate
            or (with_opening_range and opening <= item.bar.start < opening_end)
        )
        and item.bar.end <= cutoff
        and item.available_at <= cutoff
    ]
    if any(item.session_date != day for item in available):
        raise ValueError("Expected all observations to belong to the specified session")
    if len({item.instrument_id for item in available}) > 1:
        raise ValueError("Expected one instrument identity in the comparison window")
    minutes = visible_minutes(available, as_of=cutoff, session_open=opening)
    count = lookback_minutes + 2
    window = complete_minutes(minutes, first_start, count)
    opening_bars = (
        complete_minutes(minutes, opening, H1_OPENING_MINUTES) if with_opening_range else []
    )
    if window is None or opening_bars is None:
        required_windows = [(first_start, count)]
        if with_opening_range:
            required_windows.append((opening, H1_OPENING_MINUTES))
        missing = min(
            start + offset * MINUTE
            for start, length in required_windows
            for offset in range(length)
            if start + offset * MINUTE not in minutes
        )
        return TrailingCrossing("missing_minute", candidate_end, missing_start=missing)

    availability = {item.bar.start: item.available_at for item in available if item.bar is not None}
    frozen_bars, rolling_bars = window[:-2], window[1:-1]
    frozen_sum = sum((bar.close for bar in frozen_bars), Decimal(0))
    rolling_sum = sum((bar.close for bar in rolling_bars), Decimal(0))
    earlier, later = window[-2:]
    started_at_or_below = earlier.close * lookback_minutes <= frozen_sum
    later_scaled = later.close * lookback_minutes
    return TrailingCrossing(
        "compared",
        candidate_end,
        available_at=max(availability.values()),
        frozen_reference=TrailingReference(
            frozen_sum / lookback_minutes, max(availability[bar.start] for bar in frozen_bars)
        ),
        rolling_reference=TrailingReference(
            rolling_sum / lookback_minutes, max(availability[bar.start] for bar in rolling_bars)
        ),
        frozen_crossed=started_at_or_below and later_scaled > frozen_sum,
        rolling_crossed=started_at_or_below and later_scaled > rolling_sum,
        opening_range=(
            OpeningRangeCrossing(
                max(bar.high for bar in opening_bars),
                max(availability[bar.start] for bar in opening_bars),
                opening_range_stop(minutes, session_open=opening, as_of=candidate_end) is not None,
            )
            if opening_bars
            else None
        ),
    )
