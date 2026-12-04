"""Rehearse the C1 recovery comparison over synthetic completed closes."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Literal

import pandas as pd

from buddycore.contracts import MarketObservation
from tradingbuddy.data.calendar import schedule
from tradingbuddy.features import MINUTE
from tradingbuddy.research.alpaca_trade_window import (
    DELAYED_SIP_LAG,
    TradeReceipt,
    project_trade_window,
    utc_timestamp,
)
from tradingbuddy.research.opening_vwap_references import (
    OpeningAuctionReceipt,
    OpeningReferences,
    opening_vwap_references,
)
from tradingbuddy.strategies.wick_rejection import wick_geometry_matches

RecoveryStatus = Literal["paired", "close_unavailable", "reference_pair_unavailable"]


@dataclass(frozen=True)
class RecoverySample:
    reference_cutoff: pd.Timestamp
    close_cutoff: pd.Timestamp
    close: Decimal | None
    references: OpeningReferences | None = None
    reference_receipt_cutoff: pd.Timestamp | None = None


@dataclass(frozen=True)
class RecoveryComparison:
    status: RecoveryStatus
    earlier: RecoverySample
    later: RecoverySample
    including_auction_recovered: bool | None = None
    excluding_auction_recovered: bool | None = None
    later_matches_h2_wick_geometry: bool | None = None
    including_auction_frozen_recovered: bool | None = None
    excluding_auction_frozen_recovered: bool | None = None


def rehearse_vwap_recovery(
    receipts: Iterable[TradeReceipt],
    auction: OpeningAuctionReceipt | None,
    *,
    earlier: MarketObservation,
    later: MarketObservation,
    earlier_cutoff: pd.Timestamp,
    later_cutoff: pd.Timestamp,
) -> RecoveryComparison:
    """Compare VWAPs using separate event, reference receipt, and close receipt cutoffs."""
    first_cut, second_cut = map(utc_timestamp, (earlier_cutoff, later_cutoff))
    first, second = earlier.bar, later.bar
    day = earlier.session_date
    if (
        first is None
        or second is None
        or earlier.vendor_response_hash != "synthetic"
        or later.vendor_response_hash != "synthetic"
        or earlier.availability_basis != "observed_receipt"
        or later.availability_basis != "observed_receipt"
        or day is None
        or (earlier.feed, earlier.symbol, earlier.instrument_id, earlier.adjustment, day)
        != (later.feed, later.symbol, later.instrument_id, later.adjustment, later.session_date)
    ):
        raise ValueError("Expected one synthetic series of receipt-timed bars")

    (session,) = schedule(day.isoformat(), day.isoformat()).itertuples()
    interval = first.end - first.start
    if (
        not session.open < first.start < first.end == second.start < second.end <= session.close
        or interval < MINUTE
        or interval % MINUTE
        or second.end - second.start != interval
        or (first.start - session.open) % interval
        or earlier.event_time != first.start
        or later.event_time != second.start
        or first_cut > second_cut
        or second_cut.tz_convert("America/New_York").date() != day
        or first_cut.tz_convert("America/New_York").date() != day
    ):
        raise ValueError("Expected equal consecutive regular-session bars and ordered cutoffs")

    tape = tuple(receipts)
    reference_lag = DELAYED_SIP_LAG if earlier.feed == "delayed_sip" else timedelta()

    def project(observation, cutoff):
        boundary = utc_timestamp(observation.bar.start)
        reference_receipt = boundary + reference_lag
        if cutoff < max(reference_receipt, observation.available_at) or observation.bar.volume <= 0:
            return RecoverySample(
                boundary, cutoff, None, reference_receipt_cutoff=reference_receipt
            )
        window = project_trade_window(
            tape,
            feed=observation.feed,
            symbol=observation.symbol,
            start=session.open,
            end=boundary,
            as_of=reference_receipt,
        )
        pair = opening_vwap_references(window, auction)
        return RecoverySample(boundary, cutoff, observation.bar.close, pair, reference_receipt)

    first_sample = project(earlier, first_cut)
    second_sample = project(later, second_cut)
    if first_sample.close is None or second_sample.close is None:
        return RecoveryComparison("close_unavailable", first_sample, second_sample)
    old, new = first_sample.references, second_sample.references
    if old is None or new is None or old.status != "paired" or new.status != "paired":
        return RecoveryComparison("reference_pair_unavailable", first_sample, second_sample)
    first_close, second_close = first_sample.close, second_sample.close
    starts_below_inclusive = first_close < old.including_auction.price
    starts_below_exclusive = first_close < old.excluding_auction.price
    return RecoveryComparison(
        "paired",
        first_sample,
        second_sample,
        including_auction_recovered=starts_below_inclusive
        and second_close >= new.including_auction.price,
        excluding_auction_recovered=starts_below_exclusive
        and second_close >= new.excluding_auction.price,
        later_matches_h2_wick_geometry=wick_geometry_matches(second),
        including_auction_frozen_recovered=starts_below_inclusive
        and second_close >= old.including_auction.price,
        excluding_auction_frozen_recovered=starts_below_exclusive
        and second_close >= old.excluding_auction.price,
    )
