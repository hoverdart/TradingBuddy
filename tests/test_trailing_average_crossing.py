from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.features import MINUTE
from tradingbuddy.research.trailing_average_crossing import compare_trailing_crossing

OPEN = datetime(2026, 12, 4, 14, 30, tzinfo=UTC)
CLOSE = OPEN.replace(hour=21, minute=0)
CANDIDATE = OPEN + 3 * MINUTE
MARK = CANDIDATE + MINUTE
TICK = timedelta(microseconds=1)


def minute(offset, price, *, received=None, feed="synthetic", instrument="fixture", high=None):
    start = OPEN + offset * MINUTE
    end = start + MINUTE
    available = received if received is not None else end
    return MarketObservation(
        instrument_id=instrument,
        symbol="XLF",
        feed=feed,
        adjustment="raw",
        session_date=OPEN.date(),
        event_time=start,
        exchange_timestamp=start,
        received_time=available,
        retrieval_time=available,
        available_at=available,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic",
        bar=Bar(
            start=start, end=end, open=price, high=high or price, low=price, close=price, volume=1
        ),
    )


def compare(
    observations, cutoff=MARK, *, lookback=2, candidate=CANDIDATE, with_opening_range=False
):
    return compare_trailing_crossing(
        observations,
        session_open=OPEN,
        session_close=CLOSE,
        candidate_start=candidate,
        as_of=cutoff,
        lookback_minutes=lookback,
        with_opening_range=with_opening_range,
    )


@pytest.mark.parametrize(
    ("prices", "rolling_reference", "frozen_crossed", "rolling_crossed"),
    [
        ((20, 10, 14, 13), 12, False, True),
        ((10, 20, 14, 16), 17, True, False),
        ((20, 10, 15, 15), Decimal("12.5"), False, True),
        ((10, 20, 16, 90), 18, False, False),
    ],
)
def test_reference_changes_can_change_the_label_on_the_same_close_pair(
    prices, rolling_reference, frozen_crossed, rolling_crossed
):
    observations = [minute(index, price) for index, price in enumerate(prices)]
    result = compare(reversed(observations))
    assert result.status == "compared"
    assert result.frozen_reference.average == Decimal(15)
    assert result.rolling_reference.average == rolling_reference
    assert (result.frozen_crossed, result.rolling_crossed) == (frozen_crossed, rolling_crossed)
    assert result.frozen_reference.available_at == OPEN + 2 * MINUTE
    assert result.rolling_reference.available_at == CANDIDATE
    assert result.available_at == MARK


def test_late_baseline_minute_blocks_the_label_until_its_original_receipt():
    observations = [minute(i, p) for i, p in enumerate((20, 10, 14, 13))]
    observations[0] = minute(0, 20, received=MARK + TICK)
    early = compare(observations)
    assert early.status == "missing_minute"
    assert early.missing_start == OPEN
    updated = compare(observations, MARK + TICK)
    assert updated.available_at == MARK + TICK
    assert updated.frozen_reference.available_at == MARK + TICK
    assert updated.rolling_reference.available_at == CANDIDATE
    assert compare(observations) == early


def test_crossing_requires_a_completed_pair_and_complete_session_warmup():
    observations = [minute(i, p) for i, p in enumerate((20, 10, 14, 13))]
    assert compare(observations, MARK - TICK).status == "awaiting_close"
    assert compare(observations, candidate=OPEN + 2 * MINUTE).status == "warmup"
    assert compare(observations[:-1]).missing_start == CANDIDATE
    with pytest.raises(ValueError, match="positive lookback"):
        compare(observations, lookback=0)
    with pytest.raises(ValueError, match="whole-minute session"):
        compare(observations, candidate=CANDIDATE + TICK)


def test_visible_duplicate_or_mixed_input_is_rejected_without_using_future_rows():
    observations = [minute(i, p) for i, p in enumerate((20, 10, 14, 13))]
    late_duplicate = minute(3, 14, received=MARK + TICK)
    assert compare([*observations, late_duplicate]) == compare(observations)
    with pytest.raises(ValueError, match="duplicate minute"):
        compare([*observations, late_duplicate], MARK + TICK)
    with pytest.raises(ValueError, match="one symbol, feed"):
        compare([*observations[:-1], minute(3, 13, feed="different")])
    with pytest.raises(ValueError, match="one instrument"):
        compare([*observations[:-1], minute(3, 13, instrument="different")])


@pytest.mark.parametrize(
    ("earlier", "later", "opening_crossed", "trailing_crossed"),
    [(10, 11, False, True), (10, 12, False, True), (12, 13, True, False)],
)
def test_matched_references_compare_the_same_close_pair(
    earlier, later, opening_crossed, trailing_crossed
):
    candidate = OPEN + 35 * MINUTE
    decision = candidate + MINUTE
    opening = [minute(index, 10, high=12 if index == 29 else None) for index in range(30)]
    trailing = [minute(index, value) for index, value in enumerate((10, 10, earlier, later), 32)]
    future = minute(36, 90)
    result = compare([*opening, *trailing], decision, candidate=candidate, with_opening_range=True)
    assert result.status == "compared" and result.available_at == decision
    assert result.opening_range.high == Decimal(12)
    assert result.opening_range.available_at == OPEN + 30 * MINUTE
    assert result.opening_range.crossed is opening_crossed
    assert result.frozen_crossed is result.rolling_crossed is trailing_crossed
    assert (
        compare(
            [*opening, *trailing, future],
            future.available_at,
            candidate=candidate,
            with_opening_range=True,
        )
        == result
    )


def test_matched_references_withhold_both_labels_until_all_required_bars_arrive():
    candidate = OPEN + 33 * MINUTE
    decision = candidate + MINUTE
    opening = [minute(index, 10) for index in range(29)]
    late = minute(29, 10, high=12, received=decision + TICK)
    trailing = [minute(index, value) for index, value in enumerate((10, 10, 10, 11), 30)]
    observations = [*opening, late, *trailing]
    assert compare(observations, decision, candidate=candidate).frozen_crossed
    early = compare(observations, decision, candidate=candidate, with_opening_range=True)
    assert early.status == "missing_minute" and early.missing_start == late.bar.start
    assert early.opening_range is early.frozen_crossed is early.rolling_crossed is None
    complete = compare(observations, decision + TICK, candidate=candidate, with_opening_range=True)
    assert complete.available_at == complete.opening_range.available_at == decision + TICK
    assert complete.frozen_crossed and not complete.opening_range.crossed
    assert compare(observations, decision, candidate=candidate, with_opening_range=True) == early


def test_union_of_reference_inputs_must_share_one_feed_and_include_the_trailing_window():
    candidate = OPEN + 33 * MINUTE
    decision = candidate + MINUTE
    opening = [minute(index, 10) for index in range(30)]
    trailing = [minute(index, 10) for index in range(30, 34)]
    gap = compare([*opening, *trailing[1:]], decision, candidate=candidate, with_opening_range=True)
    assert gap.status == "missing_minute" and gap.missing_start == trailing[0].bar.start
    assert gap.opening_range is gap.frozen_crossed is gap.rolling_crossed is None
    with pytest.raises(ValueError, match="one symbol, feed"):
        compare(
            [minute(0, 10, feed="other"), *opening[1:], *trailing],
            decision,
            candidate=candidate,
            with_opening_range=True,
        )
    warmup = compare(opening, decision, candidate=OPEN + 29 * MINUTE, with_opening_range=True)
    assert warmup.status == "warmup"
