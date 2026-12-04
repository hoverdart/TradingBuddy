"""Describe the first completed breakout path for a research feasibility check."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from buddycore.contracts import MarketObservation, utc
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes

EASTERN = ZoneInfo("America/New_York")
Step = Literal["first_breakout", "closed_inside", "recovered", "breached_range_low"]
State = Literal["awaiting_range", "awaiting_breakout", "missing_minute", Step]


@dataclass(frozen=True)
class PathEvent:
    kind: Step
    bar_end: datetime
    available_at: datetime


@dataclass(frozen=True)
class BreakoutPath:
    status: State
    range_low: Decimal | None = None
    range_high: Decimal | None = None
    events: tuple[PathEvent, ...] = ()
    missing_start: datetime | None = None


def review_breakout_path(
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    as_of: datetime,
    range_minutes: int,
) -> BreakoutPath:
    """Require a contiguous observed path and track when each stage became knowable."""
    opening, closing, cutoff = map(utc, (session_open, session_close, as_of))
    if not opening <= cutoff <= closing or not 0 < range_minutes <= (closing - opening) // MINUTE:
        raise ValueError("Expected a cutoff and a positive opening range inside one session")
    if opening.second or opening.microsecond or (closing - opening) % MINUTE:
        raise ValueError("Expected a whole-minute session")
    day = opening.astimezone(EASTERN).date()
    if closing.astimezone(EASTERN).date() != day:
        raise ValueError("Expected a single New York session date")
    range_end = opening + range_minutes * MINUTE
    if cutoff < range_end:
        return BreakoutPath("awaiting_range")

    available = [
        item
        for item in observations
        if item.bar is not None
        and opening <= item.bar.start
        and item.bar.end <= cutoff
        and item.available_at <= cutoff
    ]
    if any(item.session_date != day for item in available):
        raise ValueError("Expected all observations to belong to the specified session")
    minutes = visible_minutes(available, as_of=cutoff, session_open=opening)
    availability = {item.bar.start: item.available_at for item in available if item.bar is not None}
    reference = complete_minutes(minutes, opening, range_minutes)
    if reference is None:
        missing = next(
            opening + offset * MINUTE
            for offset in range(range_minutes)
            if opening + offset * MINUTE not in minutes
        )
        return BreakoutPath("missing_minute", missing_start=missing)

    low, high = min(bar.low for bar in reference), max(bar.high for bar in reference)
    knowable_at = max(availability[bar.start] for bar in reference)
    events = []
    status: State = "awaiting_breakout"
    cursor = range_end
    while cursor + MINUTE <= cutoff:
        bar = minutes.get(cursor)
        if bar is None:
            return BreakoutPath("missing_minute", low, high, tuple(events), cursor)
        knowable_at = max(knowable_at, availability[cursor])
        step = None
        if status == "awaiting_breakout" and bar.close > high:
            step = "first_breakout"
        elif status in ("first_breakout", "closed_inside") and bar.close < low:
            step = "breached_range_low"
        elif status == "first_breakout" and bar.close <= high:
            step = "closed_inside"
        elif status == "closed_inside" and bar.close > high:
            step = "recovered"
        if step is not None:
            events.append(PathEvent(step, bar.end, knowable_at))
            status = step
            if status in ("recovered", "breached_range_low"):
                break
        cursor += MINUTE
    return BreakoutPath(status, low, high, tuple(events))
