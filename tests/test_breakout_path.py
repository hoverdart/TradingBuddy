from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.contracts import Bar, MarketObservation, Quote
from tradingbuddy.features import MINUTE
from tradingbuddy.research.breakout_path import (
    compare_quote_boundary,
    rehearse_bar_revision_paths,
    rehearse_common_clock_comparison,
    rehearse_quote_boundary,
    rehearse_quote_paths,
    review_breakout_path,
)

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


def compare_bar_paths(observations, revisions, cutoff):
    return rehearse_bar_revision_paths(
        observations,
        revisions,
        session_open=OPEN,
        session_close=CLOSE,
        as_of=cutoff,
        range_minutes=2,
    )


def test_opening_update_changes_the_later_range_without_changing_the_original_cutoff():
    cutoff = OPEN + 5 * MINUTE
    observations = [
        minute(0, 10),
        minute(1, 11, high=12),
        minute(2, 13),
        minute(3, 12),
        minute(4, 13),
    ]
    revision = minute(1, 11, high=13, received=cutoff + TICK)
    earlier = compare_bar_paths(observations, [revision], cutoff)
    assert earlier.latest_visible == earlier.first_published == inspect_path(observations, cutoff)
    assert earlier.first_published.status == "recovered"
    assert earlier.revised_starts == ()

    later = compare_bar_paths(observations, [revision], cutoff + TICK)
    assert later.first_published == earlier.first_published
    assert later.latest_visible.status == "awaiting_breakout"
    assert later.latest_visible.range_high == Decimal(13)
    assert later.revised_starts == (OPEN + MINUTE,)


def test_correction_to_an_inside_close_sets_the_knowledge_time_of_later_stages():
    cutoff = OPEN + 5 * MINUTE
    observations = [
        minute(0, 10),
        minute(1, 11, high=12),
        minute(2, 13),
        minute(3, 13),
        minute(4, 13),
    ]
    receipt = cutoff + 2 * TICK
    later_revision = minute(3, 12, received=receipt)
    earlier_revision = minute(3, 14, received=receipt - TICK)
    compared = compare_bar_paths(observations, [later_revision, earlier_revision], receipt)
    assert compared.first_published.status == "first_breakout"
    assert compared.latest_visible.status == "recovered"
    assert compared.latest_visible.events[0] == compared.first_published.events[0]
    assert [item.bar_end for item in compared.latest_visible.events[-2:]] == [
        cutoff - MINUTE,
        cutoff,
    ]
    assert [item.available_at for item in compared.latest_visible.events[-2:]] == [receipt, receipt]


@pytest.mark.parametrize("include_original", [False, True])
def test_unmatched_or_competing_updates_leave_the_revised_path_unresolved(include_original):
    cutoff = OPEN + 3 * MINUTE
    observations = [minute(0, 10), minute(1, 11, high=12)]
    updates = [minute(2, 12, received=cutoff + TICK)]
    if include_original:
        observations.append(minute(2, 13))
        updates.append(minute(2, 14, received=cutoff + TICK))
    result = compare_bar_paths(observations, updates, cutoff + TICK)
    assert result.first_published == inspect_path(observations, cutoff)
    assert result.latest_visible is None
    assert result.revised_starts == ()
    assert result.unresolved_starts == (OPEN + 2 * MINUTE,)


def test_mixed_revision_feed_has_no_effect_before_receipt_and_is_rejected_afterward():
    cutoff = OPEN + 2 * MINUTE
    observations = [minute(0, 10), minute(1, 11, high=12)]
    late = minute(0, 12, feed="iex", received=cutoff + TICK)
    result = compare_bar_paths(observations, [late], cutoff)
    assert result.latest_visible == result.first_published
    with pytest.raises(ValueError, match="one synthetic observed-receipt minute series"):
        compare_bar_paths(observations, [late], cutoff + TICK)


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


def quote_samples(midpoints):
    return [
        quote_observation(OPEN + index * MINUTE - 2 * TICK, bid=price - 1, ask=price + 1)
        for index, price in enumerate(midpoints, 1)
    ]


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


def test_price_agreement_requires_identical_prices_and_two_sides():
    boundary = OPEN + MINUTE
    event = boundary - TICK
    original = quote_observation(event)

    def compare(other):
        return compare_quote_boundary(
            [original, other],
            session_open=OPEN,
            session_close=CLOSE,
            boundary=boundary,
            max_quote_age=timedelta(seconds=2),
        )

    size_disagreement = compare(quote_observation(event, size=2))
    assert size_disagreement.full_book.status == "conflicting_quotes"
    assert size_disagreement.price_only.status == "ready"
    assert size_disagreement.price_only.midpoint == Decimal(11)

    different_prices_same_midpoint = compare(quote_observation(event, bid=9, ask=13))
    assert different_prices_same_midpoint.full_book.status == "conflicting_quotes"
    assert different_prices_same_midpoint.price_only.status == "conflicting_quotes"

    empty_size = compare(quote_observation(event, size=0))
    assert empty_size.full_book.status == "conflicting_quotes"
    assert empty_size.price_only.status == "unusable_quote"


def test_rehearsal_keeps_both_paths_on_the_same_boundary_schedule():
    def point(index, midpoint):
        boundary = OPEN + index * MINUTE
        return quote_observation(boundary - 2 * TICK, bid=midpoint - 1, ask=midpoint + 1)

    def evaluate(rows, cutoff):
        return rehearse_quote_paths(
            rows,
            session_open=OPEN,
            session_close=CLOSE,
            as_of=cutoff,
            range_minutes=2,
            max_quote_age=timedelta(seconds=2),
        )

    observations = [
        point(index, midpoint) for index, midpoint in enumerate([10, 12, 13, 12, 14], 1)
    ]
    conflicted_boundary = OPEN + 4 * MINUTE
    conflict = quote_observation(observations[3].event_time, bid=11, ask=13, size=2)
    recovered_boundary = OPEN + 5 * MINUTE
    result = evaluate([*observations, conflict], recovered_boundary)

    assert result.full_book.status == "missing_minute"
    assert result.full_book.blocked_sample.status == "conflicting_quotes"
    assert result.full_book.blocked_sample.boundary == conflicted_boundary
    assert [(event.kind, event.boundary) for event in result.full_book.events] == [
        ("first_breakout", OPEN + 3 * MINUTE)
    ]
    assert result.price_only.status == "recovered"
    assert result.price_only.blocked_sample is None
    assert (result.price_only.range_low, result.price_only.range_high) == (10, 12)
    assert [(event.kind, event.boundary) for event in result.price_only.events] == [
        ("first_breakout", OPEN + 3 * MINUTE),
        ("closed_inside", conflicted_boundary),
        ("recovered", recovered_boundary),
    ]

    late = quote_observation(
        conflict.event_time, available=conflicted_boundary + TICK, bid=11, ask=13, size=2
    )
    assert evaluate([*observations, late], conflicted_boundary) == evaluate(
        observations, conflicted_boundary
    )
    uncrossed = evaluate([*observations, late], recovered_boundary)
    assert uncrossed.full_book == uncrossed.price_only
    assert uncrossed.full_book.status == "recovered"


def test_a_late_first_quote_cannot_fill_an_earlier_opening_sample():
    boundary = OPEN + MINUTE
    delayed = quote_observation(boundary - TICK, available=boundary + TICK)
    second = quote_observation(boundary + MINUTE - TICK)

    def review(as_of):
        return rehearse_quote_paths(
            [delayed, second],
            session_open=OPEN,
            session_close=CLOSE,
            as_of=as_of,
            range_minutes=2,
            max_quote_age=timedelta(seconds=2),
        )

    assert review(boundary + TICK).full_book.status == "awaiting_range"
    result = review(OPEN + 2 * MINUTE)
    full = result.full_book
    assert full == result.price_only
    assert full.status == "missing_minute" and full.range_low is None
    assert full.blocked_sample.status == "missing_quote"
    assert full.blocked_sample.boundary == boundary


def common_clock(rows, cutoff, *, rule="full_book"):
    return rehearse_common_clock_comparison(
        rows,
        session_open=OPEN,
        session_close=CLOSE,
        comparison_at=cutoff,
        range_minutes=2,
        max_quote_age=timedelta(seconds=2),
        quote_rule=rule,
    )


def test_common_clock_control_preserves_a_crossing_known_before_recovery():
    rows = quote_samples([10, 12, 13, 12, 14])

    before_crossing = common_clock(rows, OPEN + 2 * MINUTE)
    assert before_crossing.status == "no_first_breakout"
    assert before_crossing.initial_breakout_control is before_crossing.recovery_arm is False
    assert before_crossing.initial_breakout_above_range is False
    assert before_crossing.recovery_above_range is False
    assert before_crossing.recovery_held_at_sampled_boundaries is False
    first_cutoff = OPEN + 3 * MINUTE
    initial = common_clock(rows, first_cutoff)
    assert initial == common_clock(rows[:3], first_cutoff)
    assert initial.initial_breakout_control is True
    assert initial.recovery_arm is False
    assert initial.initial_breakout_above_range is True
    assert initial.recovery_above_range is False
    assert initial.recovery_held_at_sampled_boundaries is False
    assert [event.kind for event in initial.path.events] == ["first_breakout"]

    recovered = common_clock(rows, OPEN + 5 * MINUTE)
    assert recovered.initial_breakout_control is True
    assert recovered.recovery_arm is True
    assert recovered.initial_breakout_above_range is recovered.recovery_above_range is True
    assert recovered.recovery_held_at_sampled_boundaries is True


@pytest.mark.parametrize("returned_midpoint", [9, 11, 12])
def test_recovery_history_current_location_and_held_boundaries_can_differ(returned_midpoint):
    mids = [10, 12, 13, 11, 14, returned_midpoint, 15]
    rows = quote_samples(mids)
    recovery_at = OPEN + 5 * MINUTE
    recovered = common_clock(rows, recovery_at)
    assert recovered == common_clock(rows[:5], recovery_at)
    assert recovered.recovery_above_range is recovered.recovery_held_at_sampled_boundaries is True

    back = common_clock(rows, recovery_at + MINUTE)
    assert back.path == recovered.path
    assert back.initial_breakout_control is back.recovery_arm is True
    assert back.initial_breakout_above_range is back.recovery_above_range is False
    assert back.recovery_held_at_sampled_boundaries is False
    assert back.first_post_recovery_failure == back.comparison_sample
    assert back.first_post_recovery_failure.midpoint == Decimal(returned_midpoint)

    renewed = common_clock(rows, recovery_at + 2 * MINUTE)
    assert renewed.path == back.path
    assert renewed.initial_breakout_above_range is renewed.recovery_above_range is True
    assert renewed.recovery_held_at_sampled_boundaries is False
    assert renewed.first_post_recovery_failure == back.first_post_recovery_failure


def test_late_reversal_cannot_rewrite_a_completed_boundary():
    mids = [10, 12, 13, 11, 14, 15, 11]
    rows = quote_samples(mids)
    boundary = OPEN + 6 * MINUTE
    reversal = quote_observation(boundary - TICK, available=boundary + TICK, bid=10, ask=12)
    original = common_clock(rows, boundary)
    assert common_clock([*rows, reversal], boundary) == original
    assert original.recovery_held_at_sampled_boundaries is True
    assert original.first_post_recovery_failure is None

    later = common_clock([*rows, reversal], boundary + MINUTE)
    assert later.recovery_arm is True
    assert later.recovery_above_range is later.recovery_held_at_sampled_boundaries is False
    assert later.first_post_recovery_failure.boundary == boundary + MINUTE


def test_common_clock_requires_quotes_even_after_a_recovery_was_observed():
    rows = quote_samples([10, 12, 13, 12, 14])
    boundary = OPEN + 6 * MINUTE
    arrived_late = quote_observation(boundary - TICK, available=boundary + TICK, bid=13, ask=15)
    blocked = common_clock([*rows, arrived_late], boundary)

    assert blocked == common_clock(rows, boundary)
    assert blocked.status == "incomplete_quotes"
    assert blocked.path.status == "recovered"
    assert blocked.blocked_sample.boundary == boundary
    assert blocked.blocked_sample.status == "stale_quote"
    assert blocked.comparison_sample == blocked.blocked_sample
    assert blocked.initial_breakout_control is blocked.recovery_arm is None
    assert blocked.initial_breakout_above_range is blocked.recovery_above_range is None
    assert blocked.recovery_held_at_sampled_boundaries is None

    next_quote = quote_samples([10, 12, 13, 12, 14, 14, 14])[-1]
    still_blocked = common_clock([*rows, arrived_late, next_quote], boundary + MINUTE)
    assert still_blocked.blocked_sample == blocked.blocked_sample
    assert still_blocked.comparison_sample.status == "ready"
    assert still_blocked.initial_breakout_control is still_blocked.recovery_arm is None
    assert still_blocked.initial_breakout_above_range is still_blocked.recovery_above_range is None
    assert still_blocked.recovery_held_at_sampled_boundaries is None


def test_common_clock_applies_one_quote_rule_to_both_arms_and_keeps_breach_visible():
    rows = quote_samples([10, 12, 13, 12, 14])
    size_conflict = quote_observation(rows[3].event_time, bid=11, ask=13, size=2)
    boundary = OPEN + 5 * MINUTE
    full = common_clock([*rows, size_conflict], boundary)
    prices = common_clock([*rows, size_conflict], boundary, rule="price_only")

    assert full.blocked_sample.status == "conflicting_quotes"
    assert full.initial_breakout_control is full.recovery_arm is None
    assert prices.initial_breakout_control is prices.recovery_arm is True
    assert prices.initial_breakout_above_range is prices.recovery_above_range is True
    assert prices.recovery_held_at_sampled_boundaries is True

    breached = common_clock(quote_samples([10, 12, 13, 9, 14]), boundary)
    assert breached.status == "breached_range_low"
    assert breached.initial_breakout_control is breached.recovery_arm is None
    assert breached.initial_breakout_above_range is breached.recovery_above_range is None
    with pytest.raises(ValueError, match="scheduled cutoff"):
        common_clock(rows, boundary + TICK)
