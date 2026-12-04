from datetime import timedelta
from decimal import Decimal

import pandas as pd
import pytest

from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.features import MINUTE
from tradingbuddy.research.alpaca_trade_window import TradeReceipt
from tradingbuddy.research.opening_vwap_references import OpeningAuctionReceipt
from tradingbuddy.research.vwap_recovery import rehearse_vwap_recovery

OPEN = pd.Timestamp("2026-12-04T14:30:00Z")
FIRST = OPEN + MINUTE
SECOND = FIRST + MINUTE
NS = pd.Timedelta(nanoseconds=1)
TICK = timedelta(microseconds=1)


def trade(stamp, key, price, *, condition=" "):
    return TradeReceipt(
        "sip",
        stamp,
        {
            "T": "t",
            "S": "XLF",
            "x": "P",
            "t": stamp.isoformat(),
            "z": "B",
            "i": key,
            "p": price,
            "s": 100,
            "c": [condition],
        },
    )


def close(start, price, *, interval=MINUTE, low=None, volume=10, source="synthetic"):
    end = start + interval
    available = end + TICK
    return MarketObservation(
        event_time=start,
        available_at=available,
        session_date=OPEN.date(),
        instrument_id="XLF",
        symbol="XLF",
        feed="sip",
        exchange_timestamp=start,
        received_time=available,
        retrieval_time=available,
        availability_basis="observed_receipt",
        vendor_response_hash=source,
        adjustment="raw",
        bar=Bar(
            start=start,
            end=end,
            open=price,
            high=price,
            low=price if low is None else low,
            close=price,
            volume=volume,
        ),
    )


def auction(available=OPEN):
    return OpeningAuctionReceipt("sip", "XLF", "P", OPEN, available, Decimal(100), 100)


def rehearse(events, evidence, *, first_cutoff=SECOND + TICK, first=None, last=None):
    return rehearse_vwap_recovery(
        events,
        evidence,
        earlier=first if first is not None else close(FIRST, 101),
        later=last if last is not None else close(SECOND, 103),
        earlier_cutoff=first_cutoff,
        later_cutoff=SECOND + MINUTE + TICK,
    )


def opening_tape():
    return [trade(OPEN, 1, 100, condition="O"), trade(OPEN + NS, 2, 104)]


def test_recovery_uses_two_different_references_on_the_same_completed_closes():
    result = rehearse([*opening_tape(), trade(SECOND, 3, 900)], auction())

    assert result.status == "paired"
    assert result.earlier.reference_cutoff == FIRST
    assert result.later.reference_cutoff == SECOND
    assert result.earlier.references == result.later.references
    assert result.later.references.including_auction.price == 102
    assert result.later.references.excluding_auction.price == 104
    assert result.including_auction_recovered is True
    assert result.excluding_auction_recovered is False


def test_recovery_requires_a_strictly_lower_first_close_and_allows_a_tied_second_close():
    result = rehearse(opening_tape(), auction(), first=close(FIRST, 102), last=close(SECOND, 104))

    assert result.including_auction_recovered is False
    assert result.excluding_auction_recovered is True


def test_auction_received_after_the_first_reference_clock_leaves_that_pair_unavailable():
    result = rehearse(opening_tape(), auction(available=FIRST + NS))
    assert result.status == "reference_pair_unavailable"
    assert result.earlier.references.status == "auction_receipt_unavailable"
    assert result.later.references.status == "paired"
    assert result.including_auction_recovered is None
    assert result.excluding_auction_recovered is None


def test_trade_correction_changes_only_the_reference_that_can_see_it():
    stamp = SECOND - NS
    correction = {
        "T": "c",
        "S": "XLF",
        "x": "P",
        "t": stamp.isoformat(),
        "z": "B",
        "oi": 2,
        "op": 104,
        "os": 100,
        "oc": [" "],
        "ci": 3,
        "cp": 108,
        "cs": 100,
        "cc": [" "],
    }
    on_time = TradeReceipt("sip", SECOND, correction)
    late = TradeReceipt("sip", SECOND + NS, correction)
    first = rehearse([*opening_tape(), on_time], auction())
    second = rehearse([*opening_tape(), late], auction())

    assert first.earlier == second.earlier
    assert first.later.references.including_auction.price == 104
    assert first.including_auction_recovered is False
    assert second.later.references.including_auction.price == 102
    assert second.including_auction_recovered is True


def test_late_or_zero_volume_close_cannot_be_reused_for_the_earlier_comparison():
    late = rehearse(opening_tape(), auction(), first_cutoff=SECOND)
    empty = rehearse(opening_tape(), auction(), first=close(FIRST, 101, volume=0))
    for result in (late, empty):
        assert result.status == "close_unavailable"
        assert result.earlier.close is None
        assert result.including_auction_recovered is None
        assert result.excluding_auction_recovered is None
    with pytest.raises(ValueError, match="synthetic series"):
        rehearse(opening_tape(), auction(), first=close(FIRST, 101, source="live"))


@pytest.mark.parametrize(("low", "matches_wick"), [(None, False), (100, True)])
def test_five_minute_comparison_checks_wick_geometry_after_the_same_recovery(low, matches_wick):
    interval = 5 * MINUTE
    earlier = close(OPEN + interval, 101, interval=interval)
    later = close(OPEN + 2 * interval, 103, interval=interval, low=low)

    result = rehearse_vwap_recovery(
        opening_tape(),
        auction(),
        earlier=earlier,
        later=later,
        earlier_cutoff=earlier.available_at,
        later_cutoff=later.available_at,
    )

    assert result.status == "paired"
    assert result.including_auction_recovered is True
    assert result.excluding_auction_recovered is False
    assert result.later_matches_h2_wick_geometry is matches_wick
