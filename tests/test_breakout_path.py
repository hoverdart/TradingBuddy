from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.features import MINUTE
from tradingbuddy.research.breakout_path import review_breakout_path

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
