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


def minute(offset, price, *, received=None, feed="synthetic", instrument="fixture"):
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
        bar=Bar(start=start, end=end, open=price, high=price, low=price, close=price, volume=1),
    )


def compare(observations, cutoff=MARK, *, lookback=2, candidate=CANDIDATE):
    return compare_trailing_crossing(
        observations,
        session_open=OPEN,
        session_close=CLOSE,
        candidate_start=candidate,
        as_of=cutoff,
        lookback_minutes=lookback,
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
