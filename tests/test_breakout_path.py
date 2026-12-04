from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.contracts import Bar, MarketObservation, Quote
from tradingbuddy.features import MINUTE
from tradingbuddy.research.breakout_path import rehearse_quote_boundary, review_breakout_path

OPEN = datetime(2026, 12, 4, 14, 30, tzinfo=UTC)
CLOSE = OPEN.replace(hour=21, minute=0)
TICK = timedelta(microseconds=1)


def minute(offset, close, *, low=None, high=None, received=None, feed="synthetic"):
    start = OPEN + offset * MINUTE
    end = start + MINUTE
    available = received if received is not None else end
    return MarketObservation(
        event_time=start,
        available_at=available,
        session_date=OPEN.date(),
        instrument_id="XLF",
        symbol="XLF",
        feed=feed,
        exchange_timestamp=start,
        received_time=available,
        retrieval_time=available,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic",
        adjustment="raw",
        bar=Bar(
            start=start,
            end=end,
            open=close,
            high=close if high is None else high,
            low=close if low is None else low,
            close=close,
            volume=1,
        ),
    )


def inspect_path(observations, cutoff):
    return review_breakout_path(
        observations,
        session_open=OPEN,
        session_close=CLOSE,
        as_of=cutoff,
        range_minutes=2,
    )


@pytest.mark.parametrize("touch", [9, 12])
def test_first_breakout_requires_a_completed_close_then_an_inclusive_return(touch):
    observations = [
        minute(0, 10, low=9),
        minute(1, 11, high=12),
        minute(2, 12, high=14),
        minute(3, 13),
        minute(4, touch),
        minute(5, 12),
        minute(6, 13),
    ]
    assert inspect_path(observations, OPEN + MINUTE).status == "awaiting_range"
    at_touch = inspect_path(observations, OPEN + 3 * MINUTE)
    assert at_touch.status == "awaiting_breakout"
    assert (at_touch.range_low, at_touch.range_high) == (Decimal(9), Decimal(12))

    recovered = inspect_path(reversed(observations), OPEN + 7 * MINUTE)
    assert recovered.status == "recovered"
    assert [(event.kind, event.bar_end) for event in recovered.events] == [
        ("first_breakout", OPEN + 4 * MINUTE),
        ("closed_inside", OPEN + 5 * MINUTE),
        ("recovered", OPEN + 7 * MINUTE),
    ]
    assert inspect_path(observations, OPEN + 8 * MINUTE) == recovered


def test_late_middle_bar_delays_recovery_even_if_the_later_bar_is_visible():
    cutoff = OPEN + 5 * MINUTE
    opening = [minute(0, 10), minute(1, 11, high=12)]
    path = [*opening, minute(2, 13), minute(3, 12, received=cutoff + TICK), minute(4, 13)]
    early = inspect_path(path, cutoff)
    assert early.status == "missing_minute"
    assert early.missing_start == OPEN + 3 * MINUTE
    assert [event.kind for event in early.events] == ["first_breakout"]
    actual = inspect_path(path, cutoff + TICK)
    assert actual.status == "recovered"
    assert actual.events[-2].available_at == actual.events[-1].available_at == cutoff + TICK
    assert actual.events[-1].bar_end == cutoff
    assert inspect_path(path, cutoff) == early


def test_gap_in_range_prevents_the_path_even_when_later_closes_are_available():
    cutoff = OPEN + 3 * MINUTE
    result = inspect_path([minute(0, 10), minute(2, 13)], cutoff)
    assert result.status == "missing_minute"
    assert result.missing_start == OPEN + MINUTE
    assert result.range_high is None and result.events == ()


def test_a_close_below_the_range_is_distinct_from_a_close_inside():
    observations = [minute(0, 10), minute(1, 11), minute(2, 13), minute(3, 9), minute(4, 13)]
    result = inspect_path(observations, OPEN + 5 * MINUTE)
    assert result.status == "breached_range_low"
    assert [event.kind for event in result.events] == ["first_breakout", "breached_range_low"]


def test_path_rejects_mixed_feeds_and_duplicate_minutes():
    first = minute(0, 10)
    second = minute(1, 11)
    cutoff = OPEN + 2 * MINUTE
    with pytest.raises(ValueError, match="one symbol, feed, adjustment and session"):
        inspect_path([first, minute(1, 11, feed="different")], cutoff)
    with pytest.raises(ValueError, match="duplicate minute bar"):
        inspect_path([first, second, second], cutoff)


def quote_observation(event, *, available=None, bid=10, ask=12, size=1):
    receipt = available if available is not None else event
    return MarketObservation(
        event_time=event,
        available_at=receipt,
        session_date=OPEN.date(),
        instrument_id="XLF",
        symbol="XLF",
        feed="synthetic",
        exchange_timestamp=event,
        received_time=receipt,
        retrieval_time=receipt,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic",
        adjustment="raw",
        quote=Quote(timestamp=event, bid=bid, ask=ask, bid_size=size, ask_size=size),
    )


def inspect_quote(observations, boundary, age=timedelta(seconds=2)):
    return rehearse_quote_boundary(
        observations,
        session_open=OPEN,
        session_close=CLOSE,
        boundary=boundary,
        max_quote_age=age,
    )


def test_sample_uses_event_time_strictly_before_boundary_and_received_availability():
    boundary = OPEN + MINUTE
    visible = quote_observation(boundary - timedelta(seconds=2), available=boundary)
    delayed = quote_observation(boundary - TICK, available=boundary + TICK, bid=14, ask=16)
    next_minute = quote_observation(boundary, bid=16, ask=18)
    pending = quote_observation(boundary - TICK, bid=16, ask=18).model_copy(
        update={"available_at": boundary + TICK}
    )
    rows = [delayed, next_minute, visible, visible, pending]

    sample = inspect_quote(rows, boundary)
    assert sample.status == "ready"
    assert sample.available_at == sample.boundary == boundary
    assert sample.event_time == visible.event_time
    assert sample.midpoint == 11
    assert inspect_quote([delayed, next_minute, pending], boundary).status == "missing_quote"
    assert inspect_quote(rows, boundary, age=timedelta(seconds=2) - TICK).status == "stale_quote"


def test_sample_stops_at_the_latest_unusable_or_conflicting_book():
    boundary = OPEN + MINUTE
    event = boundary - TICK
    earlier = quote_observation(event - TICK)
    latest = quote_observation(event)
    conflict = quote_observation(event, bid=12, ask=14)

    assert inspect_quote([earlier, latest, conflict], boundary).status == "conflicting_quotes"
    assert (
        inspect_quote([earlier, quote_observation(event, size=0)], boundary).status
        == "unusable_quote"
    )
    with pytest.raises(ValueError, match="one synthetic quote series"):
        inspect_quote([latest.model_copy(update={"feed": "iex"})], boundary)
    with pytest.raises(ValueError, match="completed same-session minute"):
        inspect_quote([latest], CLOSE + MINUTE)
