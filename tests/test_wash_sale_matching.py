from datetime import UTC, datetime, timedelta

import pytest

from buddycore.wash_sale_matching import (
    ReplacementEligibility,
    ReplacementMatch,
    ReplacementRange,
    ReviewedAcquisition,
    match_reviewed_replacements,
)
from buddycore.wash_sale_review import ClassifiedDisposition, LotPurchase, PurchaseHistoryCoverage

AS_OF = datetime(2026, 3, 10, 16, tzinfo=UTC)
SCOPE = {"account_id": "fixture-account", "instrument_id": "fixture-etf"}
COVERAGE = PurchaseHistoryCoverage(
    **SCOPE,
    event_time=AS_OF - timedelta(minutes=1),
    available_at=AS_OF,
    first_trade_date=datetime(2026, 1, 1).date(),
    last_trade_date=datetime(2026, 3, 8).date(),
)


def trade_time(month, day, hour=15):
    return datetime(2026, month, day, hour, tzinfo=UTC)


def purchase(name, at, shares):
    return LotPurchase(
        **SCOPE,
        acquisition_id=name,
        shares=shares,
        session_date=at.date(),
        event_time=at,
        available_at=at,
    )


def loss(name, origin, at, shares):
    return ClassifiedDisposition(
        **SCOPE,
        disposition_id=name,
        acquisition_id=origin,
        shares=shares,
        loss_classification="loss",
        session_date=at.date(),
        event_time=at,
        available_at=at,
    )


def review(disposition, **ranges):
    return ReplacementEligibility(
        **SCOPE,
        disposition_id=disposition.disposition_id,
        event_time=AS_OF - timedelta(minutes=1),
        available_at=AS_OF,
        acquisitions=tuple(
            ReviewedAcquisition(
                acquisition_id=name,
                eligible_ranges=tuple(
                    ReplacementRange(first_share=first, shares=shares) for first, shares in spans
                ),
            )
            for name, spans in ranges.items()
        ),
    )


def match(losses, lots, reviewed, *, cutoff=AS_OF):
    return match_reviewed_replacements(losses, lots, reviewed, coverage=COVERAGE, as_of=cutoff)


def test_earlier_disposition_gets_earlier_shares_and_a_lot_can_be_split():
    earlier = loss("earlier", "old-one", trade_time(2, 4), 3)
    later = loss("later", "old-two", trade_time(2, 5), 4)
    first_lot = purchase("first", trade_time(1, 20), 4)
    second_lot = purchase("second", trade_time(2, 6), 5)
    reviewed = [
        review(later, second=[(1, 3)], first=[(0, 4)]),
        review(earlier, second=[(1, 3)], first=[(0, 4)]),
    ]
    result = match([later, earlier], [second_lot, first_lot], reviewed)
    assert result.status == "reviewed_batch_projected"
    assert result.matches == (
        ReplacementMatch("earlier", "first", 0, 3),
        ReplacementMatch("later", "first", 3, 1),
        ReplacementMatch("later", "second", 1, 3),
    )
    assert result.unmatched_shares == (("earlier", 0), ("later", 0))


def test_unused_shares_outside_reviewed_ranges_cannot_replace_previously_assigned_shares():
    first = loss("earlier", "old-one", trade_time(2, 4), 2)
    second = loss("later", "old-two", trade_time(2, 5), 4)
    lot = purchase("replacement", trade_time(2, 6), 8)
    reviewed = [review(first, replacement=[(2, 2)]), review(second, replacement=[(1, 4)])]
    result = match([second, first], [lot], reviewed)
    assert result.matches == (
        ReplacementMatch("earlier", "replacement", 2, 2),
        ReplacementMatch("later", "replacement", 1, 1),
        ReplacementMatch("later", "replacement", 4, 1),
    )
    assert result.unmatched_shares == (("earlier", 0), ("later", 2))


def test_tied_disposition_timestamps_require_visible_original_acquisition_order():
    common = trade_time(2, 4)
    first = loss("z-sale-name", "old-z", common, 1)
    second = loss("a-sale-name", "old-a", common, 1)
    lot = purchase("replacement", trade_time(2, 6), 1)
    reviewed = [review(first, replacement=[(0, 1)]), review(second, replacement=[(0, 1)])]
    assert match([second, first], [lot], reviewed).status == "disposition_order_unresolved"

    old_z = purchase("old-z", datetime(2025, 12, 3, 15, tzinfo=UTC), 1)
    old_a = purchase("old-a", datetime(2025, 12, 4, 15, tzinfo=UTC), 1)
    result = match([second, first], [lot, old_a, old_z], reviewed)
    assert result.matches == (ReplacementMatch("z-sale-name", "replacement", 0, 1),)


def test_unseen_review_and_ambiguous_acquisition_timestamps_hold_the_batch():
    sale = loss("earlier", "old-one", trade_time(2, 4), 2)
    lots = [purchase("first", trade_time(2, 5), 1), purchase("second", trade_time(2, 5), 1)]
    reviewed = review(sale, first=[(0, 1)], second=[(0, 1)])
    assert (
        match([sale], lots, [], cutoff=AS_OF - timedelta(microseconds=1)).status
        == "history_unverified"
    )
    assert match([sale], lots, []).status == "replacement_eligibility_unavailable"
    assert match([sale], lots, [reviewed]).status == "acquisition_order_unresolved"
    with pytest.raises(ValueError, match="each flagged purchase"):
        match([sale], lots, [review(sale, first=[(0, 1)])])
    with pytest.raises(ValueError, match="Eligible ranges conflict"):
        match([sale], lots, [review(sale, first=[(1, 1)], second=[])])


def test_complete_empty_window_and_conflicting_source_lot_quantities():
    sale = loss("first", "original", trade_time(2, 4), 2)
    empty = match([sale], [], [])
    assert empty.status == "reviewed_batch_projected"
    assert empty.matches == () and empty.unmatched_shares == (("first", 2),)

    later = loss("second", "original", trade_time(2, 5), 2)
    original = purchase("original", trade_time(1, 2), 3)
    with pytest.raises(ValueError, match="exceed the shares"):
        match([sale, later], [original], [])
