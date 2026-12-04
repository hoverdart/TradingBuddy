from dataclasses import replace
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from tradingbuddy.research.arca_opening_imbalance import (
    DATASET,
    UNDEFINED_PRICE,
    OpeningImbalanceReceipt,
    review_opening_imbalance,
)


def fixture(day):
    mark = pd.Timestamp(f"{day}T09:29:55", tz="America/New_York")
    return mark, OpeningImbalanceReceipt(
        dataset=DATASET,
        symbol="XLF",
        auction_type="M",
        event_at_ns=mark.value - 100,
        vendor_received_ns=mark.value - 50,
        local_received_ns=mark.value - 1,
        available_at_ns=mark.value,
        reference_price_nanos=120_250_000_000,
        indicative_match_price_nanos=120_500_000_000,
        paired_quantity=35,
        total_imbalance_quantity=5,
        market_imbalance_quantity=2,
        side="bid",
        auction_status=1,
        freeze_status=1,
    )


@pytest.mark.parametrize(
    ("day", "basis", "price"),
    [
        (date(2025, 11, 12), "indicative_match_price", Decimal("120.50")),
        (date(2025, 11, 13), "reference_price", Decimal("120.25")),
        (date(2026, 4, 1), "reference_price", Decimal("120.25")),
    ],
)
def test_quantity_basis_changes_on_the_documented_exchange_session(day, basis, price):
    cutoff, receipt = fixture(day)
    view = review_opening_imbalance(receipt, symbol="XLF", session=day, as_of=cutoff)
    assert view.status == "observed"
    assert view.basis == basis
    assert view.basis_price == price
    assert view.receipt == receipt


def test_late_record_does_not_expose_a_clock_or_auction_mismatch_early():
    cutoff, receipt = fixture(date(2026, 12, 4))
    session = cutoff.date()
    delayed = replace(receipt, available_at_ns=cutoff.value + 1, auction_type="H")
    kwargs = {"symbol": "XLF", "session": session, "as_of": cutoff}
    earlier = review_opening_imbalance(delayed, **kwargs)
    assert earlier == review_opening_imbalance(None, **kwargs)
    assert earlier.status == "not_observed"
    assert earlier.receipt is None
    next_ns = kwargs | {"as_of": cutoff + pd.Timedelta(nanoseconds=1)}
    with pytest.raises(ValueError, match="exact-symbol Arca core"):
        review_opening_imbalance(delayed, **next_ns)
    observed = review_opening_imbalance(replace(delayed, auction_type="M"), **next_ns)
    assert observed.status == "observed"


def test_unavailable_basis_and_auction_status_are_separate():
    cutoff, receipt = fixture(date(2026, 12, 4))
    kwargs = {"symbol": "XLF", "session": cutoff.date(), "as_of": cutoff}
    bad_reference = replace(receipt, reference_price_nanos=UNDEFINED_PRICE)
    unavailable = review_opening_imbalance(bad_reference, **kwargs)
    assert unavailable.status == "basis_unavailable"
    assert unavailable.basis == "reference_price"
    assert unavailable.basis_price is None
    through_collar = review_opening_imbalance(replace(receipt, auction_status=2), **kwargs)
    assert through_collar.status == "auction_not_expected"
    assert through_collar.receipt.freeze_status == 1


def test_identity_core_window_and_receipt_order_are_required():
    cutoff, receipt = fixture(date(2026, 12, 4))
    with pytest.raises(ValueError, match="exact-symbol Arca core"):
        review_opening_imbalance(receipt, symbol="SPY", session=cutoff.date(), as_of=cutoff)
    backwards = replace(receipt, local_received_ns=receipt.vendor_received_ns - 1)
    with pytest.raises(ValueError, match="receipt clocks disagree"):
        review_opening_imbalance(backwards, symbol="XLF", session=cutoff.date(), as_of=cutoff)
    outside = cutoff.replace(second=0, minute=30)
    with pytest.raises(ValueError, match="during the Arca core"):
        review_opening_imbalance(receipt, symbol="XLF", session=cutoff.date(), as_of=outside)


def test_weekend_does_not_supply_an_auction_window():
    day = date(2026, 12, 5)
    cutoff, receipt = fixture(day)
    with pytest.raises(ValueError, match="exchange session"):
        review_opening_imbalance(receipt, symbol="XLF", session=day, as_of=cutoff)
