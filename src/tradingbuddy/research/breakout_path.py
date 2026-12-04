"""Describe the first completed breakout path for a research feasibility check."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from buddycore.contracts import MarketObservation, utc
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes
from tradingbuddy.research.alpaca_bar_revisions import project_bar_revisions
from tradingbuddy.research.quote_price_agreement import price_agreement

EASTERN = ZoneInfo("America/New_York")
Step = Literal["first_breakout", "closed_inside", "recovered", "breached_range_low"]
State = Literal["awaiting_range", "awaiting_breakout", "missing_minute", Step]
QuoteStatus = Literal[
    "ready", "missing_quote", "conflicting_quotes", "stale_quote", "unusable_quote"
]
QuoteInputRule = Literal["full_book", "price_only"]
CommonClockStatus = Literal[
    "awaiting_range", "incomplete_quotes", "no_first_breakout", "breached_range_low", "compared"
]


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


@dataclass(frozen=True)
class BarRevisionComparison:
    first_published: BreakoutPath
    latest_visible: BreakoutPath | None
    revised_starts: tuple[datetime, ...] = ()
    unresolved_starts: tuple[datetime, ...] = ()


@dataclass(frozen=True)
class QuoteBoundary:
    status: QuoteStatus
    boundary: datetime
    event_time: datetime | None = None
    available_at: datetime | None = None
    midpoint: Decimal | None = None


@dataclass(frozen=True)
class QuoteBoundaryComparison:
    full_book: QuoteBoundary
    price_only: QuoteBoundary


@dataclass(frozen=True)
class QuotePathEvent:
    kind: Step
    boundary: datetime


@dataclass(frozen=True)
class QuoteBreakoutPath:
    status: State
    range_low: Decimal | None = None
    range_high: Decimal | None = None
    events: tuple[QuotePathEvent, ...] = ()
    blocked_sample: QuoteBoundary | None = None


@dataclass(frozen=True)
class QuotePathComparison:
    full_book: QuoteBreakoutPath
    price_only: QuoteBreakoutPath


@dataclass(frozen=True)
class CommonClockComparison:
    boundary: datetime
    quote_rule: QuoteInputRule
    status: CommonClockStatus
    path: QuoteBreakoutPath
    initial_breakout_control: bool | None = None
    recovery_arm: bool | None = None
    comparison_sample: QuoteBoundary | None = None
    blocked_sample: QuoteBoundary | None = None
    initial_breakout_above_range: bool | None = None
    recovery_above_range: bool | None = None
    recovery_held_at_sampled_boundaries: bool | None = None
    first_post_recovery_failure: QuoteBoundary | None = None


def rehearse_quote_boundary(
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    boundary: datetime,
    max_quote_age: timedelta,
) -> QuoteBoundary:
    """Sample a synthetic book using the original minute boundary."""
    return compare_quote_boundary(
        observations,
        session_open=session_open,
        session_close=session_close,
        boundary=boundary,
        max_quote_age=max_quote_age,
    ).full_book


def compare_quote_boundary(
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    boundary: datetime,
    max_quote_age: timedelta,
) -> QuoteBoundaryComparison:
    """Compare full-book and price agreement at one synthetic receipt cutoff."""
    opening, closing, cutoff = map(utc, (session_open, session_close, boundary))
    elapsed = cutoff - opening
    day = opening.astimezone(EASTERN).date()
    if (
        opening.second
        or opening.microsecond
        or elapsed < MINUTE
        or elapsed % MINUTE
        or cutoff > closing
        or closing.astimezone(EASTERN).date() != day
        or (closing - opening) % MINUTE
        or max_quote_age <= timedelta()
    ):
        raise ValueError("Expected a completed same-session minute and a positive quote age")
    visible = [
        item
        for item in observations
        if opening <= item.event_time < cutoff and item.available_at <= cutoff
    ]
    if not visible:
        missing = QuoteBoundary("missing_quote", cutoff)
        return QuoteBoundaryComparison(missing, missing)
    if (
        any(item.feed != "synthetic" or item.session_date != day for item in visible)
        or len({(item.symbol, item.instrument_id, item.adjustment) for item in visible}) != 1
    ):
        raise ValueError("Expected one synthetic quote series for the specified session")

    stamp = max(item.event_time for item in visible)
    latest = [item for item in visible if item.event_time == stamp]
    if any(
        item.quote is None
        or item.quote.timestamp != stamp
        or item.exchange_timestamp != stamp
        or item.received_time is None
        or item.received_time < stamp
        for item in latest
    ):
        unusable = QuoteBoundary("unusable_quote", cutoff, stamp)
        return QuoteBoundaryComparison(unusable, unusable)
    books = {item.quote for item in latest if item.quote is not None}
    agreement = price_agreement(
        (book.bid, book.ask, bool(book.bid_size and book.ask_size)) for book in books
    )
    conflicting = QuoteBoundary("conflicting_quotes", cutoff, stamp)
    if agreement == "conflicting_quotes":
        return QuoteBoundaryComparison(conflicting, conflicting)
    if agreement == "unusable_quote":
        sample = QuoteBoundary("unusable_quote", cutoff, stamp)
    elif cutoff - stamp > max_quote_age:
        sample = QuoteBoundary("stale_quote", cutoff, stamp)
    else:
        book = next(iter(books))
        sample = QuoteBoundary(
            "ready",
            cutoff,
            stamp,
            min(item.available_at for item in latest),
            (book.bid + book.ask) / 2,
        )
    return QuoteBoundaryComparison(conflicting if len(books) > 1 else sample, sample)


def rehearse_quote_paths(
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    as_of: datetime,
    range_minutes: int,
    max_quote_age: timedelta,
) -> QuotePathComparison:
    """Rehearse both paths on synthetic quotes sampled at their original boundaries."""
    opening, closing, cutoff = map(utc, (session_open, session_close, as_of))
    _, range_end = _opening_window(opening, closing, cutoff, range_minutes)
    if max_quote_age <= timedelta():
        raise ValueError("Expected a positive quote age")
    if cutoff < range_end:
        awaiting = QuoteBreakoutPath("awaiting_range")
        return QuotePathComparison(awaiting, awaiting)

    samples = _quote_samples(observations, opening, closing, cutoff, max_quote_age)
    return QuotePathComparison(
        _sampled_breakout_path([row.full_book for row in samples], range_minutes),
        _sampled_breakout_path([row.price_only for row in samples], range_minutes),
    )


def rehearse_common_clock_comparison(
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    comparison_at: datetime,
    range_minutes: int,
    max_quote_age: timedelta,
    quote_rule: QuoteInputRule,
) -> CommonClockComparison:
    """Compare historical path and current price conditions at one synthetic boundary."""
    opening, closing, cutoff = map(utc, (session_open, session_close, comparison_at))
    _, range_end = _opening_window(opening, closing, cutoff, range_minutes)
    if (
        (cutoff - opening) % MINUTE
        or max_quote_age <= timedelta()
        or quote_rule not in ("full_book", "price_only")
    ):
        raise ValueError("Expected a scheduled cutoff, positive quote age, and one quote rule")
    if cutoff < range_end:
        return CommonClockComparison(
            cutoff, quote_rule, "awaiting_range", QuoteBreakoutPath("awaiting_range")
        )

    samples = [
        row.full_book if quote_rule == "full_book" else row.price_only
        for row in _quote_samples(observations, opening, closing, cutoff, max_quote_age)
    ]
    path = _sampled_breakout_path(samples, range_minutes)
    comparison_sample = samples[-1]
    blocked = next((item for item in samples if item.status != "ready"), None)
    if blocked is not None:
        return CommonClockComparison(
            cutoff,
            quote_rule,
            "incomplete_quotes",
            path,
            comparison_sample=comparison_sample,
            blocked_sample=blocked,
        )
    if path.status == "breached_range_low":
        return CommonClockComparison(
            cutoff, quote_rule, "breached_range_low", path, comparison_sample=comparison_sample
        )
    if not path.events:
        return CommonClockComparison(
            cutoff,
            quote_rule,
            "no_first_breakout",
            path,
            initial_breakout_control=False,
            recovery_arm=False,
            comparison_sample=comparison_sample,
            initial_breakout_above_range=False,
            recovery_above_range=False,
            recovery_held_at_sampled_boundaries=False,
        )
    recovered = path.status == "recovered"
    above_range = comparison_sample.midpoint > path.range_high
    failure = None
    if recovered:
        recovery_at = path.events[-1].boundary
        failure = next(
            (
                sample
                for sample in samples
                if sample.boundary > recovery_at and sample.midpoint <= path.range_high
            ),
            None,
        )
    return CommonClockComparison(
        cutoff,
        quote_rule,
        "compared",
        path,
        initial_breakout_control=True,
        recovery_arm=recovered,
        comparison_sample=comparison_sample,
        initial_breakout_above_range=above_range,
        recovery_above_range=recovered and above_range,
        recovery_held_at_sampled_boundaries=recovered and failure is None,
        first_post_recovery_failure=failure,
    )


def _quote_samples(
    observations: Iterable[MarketObservation],
    opening: datetime,
    closing: datetime,
    cutoff: datetime,
    max_quote_age: timedelta,
) -> list[QuoteBoundaryComparison]:
    quotes = tuple(observations)
    return [
        compare_quote_boundary(
            quotes,
            session_open=opening,
            session_close=closing,
            boundary=opening + (index + 1) * MINUTE,
            max_quote_age=max_quote_age,
        )
        for index in range((cutoff - opening) // MINUTE)
    ]


def _sampled_breakout_path(samples: list[QuoteBoundary], range_minutes: int) -> QuoteBreakoutPath:
    prices = []
    for row in samples[:range_minutes]:
        if row.midpoint is None:
            return QuoteBreakoutPath("missing_minute", blocked_sample=row)
        prices.append(row.midpoint)
    low, high = min(prices), max(prices)
    events = []
    status: State = "awaiting_breakout"
    for row in samples[range_minutes:]:
        if row.midpoint is None:
            return QuoteBreakoutPath("missing_minute", low, high, tuple(events), row)
        step = _path_step(status, row.midpoint, low, high)
        if step is not None:
            events.append(QuotePathEvent(step, row.boundary))
            status = step
            if status in ("recovered", "breached_range_low"):
                break
    return QuoteBreakoutPath(status, low, high, tuple(events))


def _opening_window(
    opening: datetime, closing: datetime, cutoff: datetime, range_minutes: int
) -> tuple[date, datetime]:
    if not opening <= cutoff <= closing or not 0 < range_minutes <= (closing - opening) // MINUTE:
        raise ValueError("Expected a cutoff and a positive opening range inside one session")
    if opening.second or opening.microsecond or (closing - opening) % MINUTE:
        raise ValueError("Expected a whole-minute session")
    day = opening.astimezone(EASTERN).date()
    if closing.astimezone(EASTERN).date() != day:
        raise ValueError("Expected a single New York session date")
    return day, opening + range_minutes * MINUTE


def _path_step(status: State, price: Decimal, low: Decimal, high: Decimal) -> Step | None:
    if status == "awaiting_breakout" and price > high:
        return "first_breakout"
    if status in ("first_breakout", "closed_inside") and price < low:
        return "breached_range_low"
    if status == "first_breakout" and price <= high:
        return "closed_inside"
    if status == "closed_inside" and price > high:
        return "recovered"
    return None


def _completed_visible_bars(
    observations: Iterable[MarketObservation], opening: datetime, cutoff: datetime
) -> list[MarketObservation]:
    return [
        item
        for item in observations
        if item.bar is not None
        and opening <= item.bar.start
        and item.bar.end <= cutoff
        and item.available_at <= cutoff
    ]


def rehearse_bar_revision_paths(
    observations: Iterable[MarketObservation],
    revisions: Iterable[MarketObservation],
    *,
    session_open: datetime,
    session_close: datetime,
    as_of: datetime,
    range_minutes: int,
) -> BarRevisionComparison:
    """Compare synthetic bar paths under the same cutoff and different update rules."""
    opening, closing, cutoff = map(utc, (session_open, session_close, as_of))
    day, range_end = _opening_window(opening, closing, cutoff, range_minutes)
    if cutoff < range_end:
        waiting = BreakoutPath("awaiting_range")
        return BarRevisionComparison(waiting, waiting)

    originals = _completed_visible_bars(observations, opening, cutoff)
    updates = _completed_visible_bars(revisions, opening, cutoff)
    visible = originals + updates
    if (
        any(
            item.feed != "synthetic"
            or item.session_date != day
            or item.availability_basis != "observed_receipt"
            or item.event_time != item.bar.start
            or item.bar.end - item.bar.start != MINUTE
            or (item.bar.start - opening) % MINUTE
            for item in visible
        )
        or len({(item.symbol, item.instrument_id, item.adjustment) for item in visible}) > 1
    ):
        raise ValueError("Expected one synthetic observed-receipt minute series for the session")

    def inspect(series):
        return review_breakout_path(
            series,
            session_open=opening,
            session_close=closing,
            as_of=cutoff,
            range_minutes=range_minutes,
        )

    first = inspect(originals)
    source, latest, unresolved = project_bar_revisions(
        originals, sorted(updates, key=lambda item: item.available_at), cutoff
    )
    revised_starts = tuple(sorted(start for _, start in latest))
    unresolved_starts = tuple(sorted(start for _, start in unresolved))
    return BarRevisionComparison(
        first,
        None if unresolved else inspect((source | latest).values()),
        revised_starts,
        unresolved_starts,
    )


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
    day, range_end = _opening_window(opening, closing, cutoff, range_minutes)
    if cutoff < range_end:
        return BreakoutPath("awaiting_range")

    available = _completed_visible_bars(observations, opening, cutoff)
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
        step = _path_step(status, bar.close, low, high)
        if step is not None:
            events.append(PathEvent(step, bar.end, knowable_at))
            status = step
            if status in ("recovered", "breached_range_low"):
                break
        cursor += MINUTE
    return BreakoutPath(status, low, high, tuple(events))
