from dataclasses import replace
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


def trade(stamp, key, price, *, condition=" ", available=None, feed="sip"):
    return TradeReceipt(
        feed,
        stamp if available is None else available,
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


def close(
    start,
    price,
    *,
    interval=MINUTE,
    low=None,
    high=None,
    volume=10,
    source="synthetic",
    available=None,
    feed="sip",
):
    end = start + interval
    available = end + TICK if available is None else available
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
        vendor_response_hash=source,
        adjustment="raw",
        bar=Bar(
            start=start,
            end=end,
            open=price,
            high=price if high is None else high,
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
    assert result.earlier.reference_receipt_cutoff == FIRST
    assert result.later.reference_receipt_cutoff == SECOND
    assert result.earlier.references == result.later.references
    assert result.later.references.including_auction.price == 102
    assert result.later.references.excluding_auction.price == 104
    assert result.including_auction_recovered is True
    assert result.excluding_auction_recovered is False
    assert result.including_auction_frozen_recovered is True
    assert result.excluding_auction_frozen_recovered is False


def test_recovery_requires_a_strictly_lower_first_close_and_allows_a_tied_second_close():
    result = rehearse(opening_tape(), auction(), first=close(FIRST, 102), last=close(SECOND, 104))

    assert result.including_auction_recovered is False
    assert result.excluding_auction_recovered is True
    assert result.including_auction_frozen_recovered is False
    assert result.excluding_auction_frozen_recovered is True


@pytest.mark.parametrize(
    (
        "intervening_price",
        "later_close",
        "latest_inclusive",
        "latest_exclusive",
        "updated_crossing",
    ),
    [(92, 100, "99.6", "99.5", True), (120, 104, "105.2", "106.5", False)],
)
@pytest.mark.parametrize("interval", [MINUTE, 5 * MINUTE])
def test_updated_vwap_and_frozen_vwap_can_disagree_on_both_auction_definitions(
    intervening_price, later_close, latest_inclusive, latest_exclusive, updated_crossing, interval
):
    first_start = OPEN + interval
    second_start = first_start + interval
    tape = [
        *opening_tape(),
        trade(first_start, 3, 101),
        trade(first_start + NS, 4, intervening_price),
        trade(second_start - NS, 5, 101),
    ]
    first = close(
        first_start,
        101,
        interval=interval,
        low=min(101, intervening_price),
        high=max(101, intervening_price),
        volume=300,
    )
    second = close(second_start, later_close, interval=interval, volume=100)
    result = rehearse_vwap_recovery(
        tape,
        auction(),
        earlier=first,
        later=second,
        earlier_cutoff=first.available_at,
        later_cutoff=second.available_at,
    )

    assert result.status == "paired"
    assert result.earlier.references.including_auction.price == 102
    assert result.earlier.references.excluding_auction.price == 104
    assert result.later.references.including_auction.price == Decimal(latest_inclusive)
    assert result.later.references.excluding_auction.price == Decimal(latest_exclusive)
    assert result.including_auction_recovered is updated_crossing
    assert result.excluding_auction_recovered is updated_crossing
    assert result.including_auction_frozen_recovered is (not updated_crossing)
    assert result.excluding_auction_frozen_recovered is (not updated_crossing)


def test_auction_received_after_the_first_reference_clock_leaves_that_pair_unavailable():
    result = rehearse(opening_tape(), auction(available=FIRST + NS))
    assert result.status == "reference_pair_unavailable"
    assert result.earlier.references.status == "auction_receipt_unavailable"
    assert result.later.references.status == "paired"
    assert result.including_auction_recovered is None
    assert result.excluding_auction_recovered is None
    assert result.including_auction_frozen_recovered is None
    assert result.excluding_auction_frozen_recovered is None


def test_missing_later_reference_leaves_the_matched_comparison_unavailable():
    cancellation = TradeReceipt(
        "sip",
        SECOND,
        {
            "T": "x",
            "S": "XLF",
            "x": "P",
            "t": (SECOND - NS).isoformat(),
            "z": "B",
            "i": 2,
            "p": 104,
            "s": 100,
            "a": "C",
        },
    )
    result = rehearse([*opening_tape(), cancellation], auction())
    assert result.status == "reference_pair_unavailable"
    assert result.earlier.references.status == "paired"
    assert result.later.references.status == "paired_vwap_unavailable"
    assert result.including_auction_recovered is None
    assert result.excluding_auction_recovered is None
    assert result.including_auction_frozen_recovered is None
    assert result.excluding_auction_frozen_recovered is None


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
    assert (
        first.including_auction_frozen_recovered
        is second.including_auction_frozen_recovered
        is True
    )


def test_late_or_zero_volume_close_cannot_be_reused_for_the_earlier_comparison():
    late = rehearse(opening_tape(), auction(), first_cutoff=SECOND)
    empty = rehearse(opening_tape(), auction(), first=close(FIRST, 101, volume=0))
    for result in (late, empty):
        assert result.status == "close_unavailable"
        assert result.earlier.close is None
        assert result.including_auction_recovered is None
        assert result.excluding_auction_recovered is None
        assert result.including_auction_frozen_recovered is None
        assert result.excluding_auction_frozen_recovered is None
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


def delayed_five_minute_inputs():
    feed = "delayed_sip"
    interval = 5 * MINUTE
    first_start = OPEN + interval
    second_start = first_start + interval
    first_reference = pd.Timestamp("2026-12-04T14:50:00Z")
    second_reference = pd.Timestamp("2026-12-04T14:55:00Z")
    last_cutoff = pd.Timestamp("2026-12-04T15:00:00Z")
    first = close(first_start, 101, interval=interval, available=second_reference, feed=feed)
    last = close(second_start, 103, interval=interval, available=last_cutoff + TICK, feed=feed)
    delayed_open = pd.Timestamp("2026-12-04T14:45:00Z")
    tape = [
        trade(OPEN, 1, 100, condition="O", available=delayed_open, feed=feed),
        trade(OPEN + NS, 2, 104, available=delayed_open + NS, feed=feed),
        trade(first_start, 3, 90, available=first_reference, feed=feed),
        trade(first_start - NS, 4, 110, available=first_reference + NS, feed=feed),
        trade(second_start - NS, 5, 150, available=last_cutoff - NS, feed=feed),
    ]
    return tape, {
        "earlier": first,
        "later": last,
        "earlier_cutoff": second_reference,
        "later_cutoff": last_cutoff + TICK,
    }


def test_delayed_vwap_fixes_event_and_receipt_boundaries_independently_of_the_close():
    tape, inputs = delayed_five_minute_inputs()
    evidence = auction(available=pd.Timestamp("2026-12-04T14:46:05Z"))
    nominal_close = pd.Timestamp("2026-12-04T15:00:00Z")
    original = rehearse_vwap_recovery(tape, evidence, **{**inputs, "later_cutoff": nominal_close})
    assert original.status == "close_unavailable"
    assert original.later.close is None
    assert original.later.references is None
    result = rehearse_vwap_recovery(tape, evidence, **inputs)

    assert result.status == "paired"
    assert result.earlier == original.earlier
    assert result.earlier.reference_cutoff == OPEN + 5 * MINUTE
    assert result.earlier.reference_receipt_cutoff == pd.Timestamp("2026-12-04T14:50:00Z")
    assert result.later.reference_cutoff == OPEN + 10 * MINUTE
    assert result.later.reference_receipt_cutoff == pd.Timestamp("2026-12-04T14:55:00Z")
    assert result.earlier.references.including_auction.price == 102
    assert result.earlier.references.excluding_auction.price == 104
    assert result.earlier.references.including_auction.eligible_shares == 200
    assert result.later.references.including_auction.price == 101
    assert result.later.references.excluding_auction.price == Decimal(304) / 3
    assert result.later.references.including_auction.eligible_shares == 400
    assert result.excluding_auction_recovered is True
    assert result.excluding_auction_frozen_recovered is False


def test_independent_auction_receipt_requires_a_visible_matching_delayed_trade():
    tape, inputs = delayed_five_minute_inputs()
    first_reference = pd.Timestamp("2026-12-04T14:50:00Z")
    on_time = auction(available=first_reference)
    after = replace(on_time, available_at=first_reference + NS)
    assert rehearse_vwap_recovery(tape, on_time, **inputs).status == "paired"
    late = rehearse_vwap_recovery(tape, after, **inputs)
    assert late.status == "reference_pair_unavailable"
    assert late.earlier.references.status == "auction_receipt_unavailable"
    assert late.later.references.status == "paired"

    mismatched = rehearse_vwap_recovery(tape, replace(on_time, price=Decimal(999)), **inputs)
    assert mismatched.earlier.references.status == "auction_trade_unmatched"
    assert mismatched.earlier.references.including_auction.price == 102
    with pytest.raises(ValueError, match="disagrees with the window"):
        rehearse_vwap_recovery(tape, replace(on_time, feed="iex"), **inputs)
    with pytest.raises(ValueError, match="disagrees with feed"):
        rehearse_vwap_recovery([replace(tape[0], feed="sip"), *tape[1:]], on_time, **inputs)
