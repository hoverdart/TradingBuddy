"""Compare eligible-trade VWAPs with and without a confirmed Arca opening print."""

from dataclasses import dataclass
from decimal import Decimal

import pandas as pd

from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.alpaca_trade_window import (
    TradeVwap,
    TradeWindow,
    trade_vwap,
    utc_timestamp,
)

ARCA = "P"
ARCA_FUNDS = ("SPY", "XLF")


@dataclass(frozen=True)
class OpeningAuctionReceipt:
    feed: str
    symbol: str
    venue: str
    event_at: pd.Timestamp
    available_at: pd.Timestamp
    price: Decimal
    shares: int


@dataclass(frozen=True)
class OpeningReferences:
    status: str
    including_auction: TradeVwap
    excluding_auction: TradeVwap | None = None
    opening_trade_id: int | None = None


def opening_vwap_references(
    window: TradeWindow, auction: OpeningAuctionReceipt | None
) -> OpeningReferences:
    day = window.session_date.isoformat()
    calendar = schedule(day, day)
    if window.symbol not in ARCA_FUNDS or calendar.empty or window.start != calendar.open.iloc[0]:
        raise ValueError("Expected a window starting at the core open for SPY or XLF")

    inclusive = trade_vwap(window.trades)
    if auction is None:
        return OpeningReferences("auction_receipt_unavailable", inclusive)
    available = utc_timestamp(auction.available_at)
    if available > window.as_of:
        return OpeningReferences("auction_receipt_unavailable", inclusive)
    event = utc_timestamp(auction.event_at)
    # A SIP auction receipt can identify a print already present in the delayed trade window.
    compatible_auction_source = auction.feed == window.feed or (window.feed, auction.feed) == (
        "delayed_sip",
        "sip",
    )
    if (
        not compatible_auction_source
        or auction.symbol != window.symbol
        or auction.venue != ARCA
        or not window.start <= event < window.start + pd.Timedelta(minutes=1)
        or event > available
        or not isinstance(auction.price, Decimal)
        or not auction.price.is_finite()
        or auction.price <= 0
        or type(auction.shares) is not int
        or auction.shares <= 0
    ):
        raise ValueError("Opening auction receipt disagrees with the window or has invalid terms")

    matches = {
        (trade.venue, trade.original_trade_id)
        for trade in window.opening_trade_versions
        if trade.venue == ARCA
        and (trade.event_at, trade.terms.price, trade.terms.shares)
        == (event, auction.price, auction.shares)
    }
    if len(matches) != 1:
        status = "auction_trade_ambiguous" if matches else "auction_trade_unmatched"
        return OpeningReferences(status, inclusive)

    opening_key = matches.pop()
    exclusive = trade_vwap(
        trade for trade in window.trades if (trade.venue, trade.original_trade_id) != opening_key
    )
    status = (
        "paired"
        if inclusive.price is not None and exclusive.price is not None
        else "paired_vwap_unavailable"
    )
    return OpeningReferences(status, inclusive, exclusive, opening_key[1])
