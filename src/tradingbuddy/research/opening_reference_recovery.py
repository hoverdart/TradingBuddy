"""Compare crossing evidence for two frozen opening VWAP definitions."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from buddycore.contracts import MarketObservation, utc
from tradingbuddy.data.calendar import schedule
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes
from tradingbuddy.research.alpaca_trade_window import TradeWindow
from tradingbuddy.research.opening_vwap_references import (
    OpeningAuctionReceipt,
    opening_vwap_references,
)


@dataclass(frozen=True)
class RecoveryComparison:
    status: str
    including_auction_crossed: bool | None = None
    excluding_auction_crossed: bool | None = None


def compare_opening_recovery(
    opening: TradeWindow,
    auction: OpeningAuctionReceipt | None,
    observations: Iterable[MarketObservation],
    *,
    first_minute: datetime,
    as_of: datetime,
) -> RecoveryComparison:
    """Compare the same two timed closes against both opening reference prices."""
    cutoff, first = utc(as_of), utc(first_minute)
    second = first + MINUTE
    completion = second + MINUTE
    day = opening.session_date.isoformat()
    session = schedule(day, day)
    if (
        session.empty
        or opening.start != session.open.iloc[0]
        or opening.end - opening.start != 2 * MINUTE
        or opening.as_of < opening.end
        or first < opening.end
        or (first - opening.start) % MINUTE
        or completion > session.close.iloc[0]
    ):
        raise ValueError("Expected a two-minute opening window and two later XNYS minutes")

    if cutoff < completion:
        return RecoveryComparison("bar_pair_unavailable")
    if opening.as_of > second:
        return RecoveryComparison("opening_reference_late")
    references = opening_vwap_references(opening, auction)
    if references.status != "paired":
        return RecoveryComparison(references.status)

    selected = [
        item
        for item in observations
        if item.available_at <= cutoff
        and item.bar is not None
        and item.bar.start in (first, second)
    ]
    if (
        any(
            item.symbol != opening.symbol
            or item.feed != opening.feed
            or item.session_date != opening.session_date
            or item.adjustment != "raw"
            or item.availability_basis != "observed_receipt"
            or item.event_time != item.bar.start
            or item.exchange_timestamp != item.bar.start
            for item in selected
        )
        or len({item.instrument_id for item in selected}) > 1
    ):
        raise ValueError("Comparison bars require one observed raw instrument, feed and session")
    pair = complete_minutes(
        visible_minutes(selected, as_of=cutoff, session_open=opening.start), first, 2
    )
    if pair is None or any(bar.volume == 0 for bar in pair):
        return RecoveryComparison("bar_pair_unavailable")

    earlier, later = pair
    inclusive = references.including_auction.price
    exclusive = references.excluding_auction.price
    return RecoveryComparison(
        "compared",
        earlier.close < inclusive <= later.close,
        earlier.close < exclusive <= later.close,
    )
