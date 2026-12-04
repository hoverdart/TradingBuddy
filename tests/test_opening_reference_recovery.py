from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.research.alpaca_trade_window import TradeReceipt, project_trade_window
from tradingbuddy.research.opening_reference_recovery import (
    RecoveryComparison,
    compare_opening_recovery,
)
from tradingbuddy.research.opening_vwap_references import OpeningAuctionReceipt

OPEN = datetime(2026, 12, 4, 14, 30, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
FIRST = OPEN + 2 * MINUTE
SECOND = FIRST + MINUTE
END = SECOND + MINUTE
ONE_US = timedelta(microseconds=1)


def opening_reference(*, frozen=FIRST):
    def trade(identifier, price, conditions):
        return TradeReceipt(
            "sip",
            pd.Timestamp(OPEN),
            {
                "T": "t",
                "S": "SPY",
                "x": "P",
                "t": OPEN.isoformat(),
                "z": "B",
                "i": identifier,
                "p": price,
                "s": 100,
                "c": conditions,
            },
        )

    window = project_trade_window(
        [trade(1, 98, [" ", "O"]), trade(2, 102, [" "])],
        feed="sip",
        symbol="SPY",
        start=pd.Timestamp(OPEN),
        end=pd.Timestamp(FIRST),
        as_of=pd.Timestamp(frozen),
    )
    auction = OpeningAuctionReceipt(
        "sip", "SPY", "P", pd.Timestamp(OPEN), pd.Timestamp(FIRST), Decimal(98), 100
    )
    return window, auction


def observed_minute(start, close, *, available=None, feed="sip", volume=10):
    end = start + MINUTE
    receipt = available if available is not None else end
    return MarketObservation(
        event_time=start,
        available_at=receipt,
        session_date=OPEN.date(),
        instrument_id="fixture-spy",
        symbol="SPY",
        feed=feed,
        exchange_timestamp=start,
        received_time=receipt,
        retrieval_time=receipt,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic-bar",
        adjustment="raw",
        bar=Bar(
            start=start, end=end, open=close, high=close, low=close, close=close, volume=volume
        ),
    )


def test_same_two_closes_distinguish_the_frozen_references_without_tuning_a_boundary():
    window, auction = opening_reference()
    result = compare_opening_recovery(
        window,
        auction,
        [observed_minute(FIRST, 99), observed_minute(SECOND, 100)],
        first_minute=FIRST,
        as_of=END,
    )
    assert result == RecoveryComparison("compared", True, False)
    other = compare_opening_recovery(
        window,
        auction,
        [observed_minute(FIRST, 100), observed_minute(SECOND, 102)],
        first_minute=FIRST,
        as_of=END,
    )
    assert other == RecoveryComparison("compared", False, True)


def test_late_auction_evidence_leaves_both_arms_unresolved_at_the_original_reference_freeze():
    window, auction = opening_reference(frozen=SECOND)
    slow = replace(auction, available_at=pd.Timestamp(SECOND + ONE_US))
    bars = [observed_minute(FIRST, 99), observed_minute(SECOND, 100)]
    assert compare_opening_recovery(
        window, slow, bars, first_minute=FIRST, as_of=END
    ) == RecoveryComparison("auction_receipt_unavailable")
    later_window, _ = opening_reference(frozen=SECOND + ONE_US)
    assert compare_opening_recovery(
        later_window, slow, bars, first_minute=FIRST, as_of=END
    ) == RecoveryComparison("opening_reference_late")


def test_bars_require_their_original_receipt_pair_and_a_single_series():
    window, auction = opening_reference()
    first = observed_minute(FIRST, 99)
    late = observed_minute(SECOND, 101, available=END + ONE_US)
    comparison = compare_opening_recovery(
        window, auction, [first, late], first_minute=FIRST, as_of=END
    )
    assert comparison == RecoveryComparison("bar_pair_unavailable")
    assert compare_opening_recovery(
        window, auction, [first, late], first_minute=FIRST, as_of=END + ONE_US
    ) == RecoveryComparison("compared", True, False)
    assert (
        compare_opening_recovery(
            window, auction, [late], first_minute=FIRST, as_of=END + ONE_US
        ).status
        == "bar_pair_unavailable"
    )
    assert (
        compare_opening_recovery(
            window,
            auction,
            [first, observed_minute(SECOND, 101, volume=0)],
            first_minute=FIRST,
            as_of=END,
        ).status
        == "bar_pair_unavailable"
    )
    with pytest.raises(ValueError, match="one observed raw instrument"):
        compare_opening_recovery(
            window,
            auction,
            [first, observed_minute(SECOND, 101, feed="iex")],
            first_minute=FIRST,
            as_of=END,
        )
    with pytest.raises(ValueError, match="duplicate minute bar"):
        compare_opening_recovery(
            window, auction, [first, first, late], first_minute=FIRST, as_of=END + ONE_US
        )
