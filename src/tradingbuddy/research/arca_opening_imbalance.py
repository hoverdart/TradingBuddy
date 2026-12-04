"""Interpret one normalized Arca core opening imbalance at a research cutoff."""

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

import pandas as pd

from buddycore.contracts import utc
from tradingbuddy.data.calendar import schedule

DATASET = "ARCX.PILLAR"
ARCA_ETFS = frozenset({"SPY", "XLF"})
EASTERN = ZoneInfo("America/New_York")
REFERENCE_PRICE_START = date(2025, 11, 13)
UNDEFINED_PRICE = (1 << 63) - 1
Basis = Literal["indicative_match_price", "reference_price"]
State = Literal["not_observed", "basis_unavailable", "auction_not_expected", "observed"]


@dataclass(frozen=True)
class OpeningImbalanceReceipt:
    dataset: str
    symbol: str
    auction_type: str
    event_at_ns: int
    vendor_received_ns: int
    local_received_ns: int
    available_at_ns: int
    reference_price_nanos: int
    indicative_match_price_nanos: int
    paired_quantity: int
    total_imbalance_quantity: int
    market_imbalance_quantity: int
    side: Literal["ask", "bid", "none"]
    auction_status: int
    freeze_status: int


@dataclass(frozen=True)
class OpeningImbalanceEvidence:
    status: State
    session_date_et: date
    basis: Basis | None = None
    basis_price: Decimal | None = None
    receipt: OpeningImbalanceReceipt | None = None


def review_opening_imbalance(
    receipt: OpeningImbalanceReceipt | None, *, symbol: str, session: date, as_of: datetime
) -> OpeningImbalanceEvidence:
    """Check clocks and input semantics without inferring feed completeness."""
    cutoff = pd.Timestamp(utc(as_of))
    market = schedule(session.isoformat(), session.isoformat())
    if market.empty:
        raise ValueError("Expected an exchange session for the Arca core opening auction")
    publication = pd.Timestamp(datetime.combine(session, time(8), EASTERN)).value
    opening = market.open.iloc[0].value
    if symbol not in ARCA_ETFS or not publication <= cutoff.value < opening:
        raise ValueError("Expected SPY or XLF and a cutoff during the Arca core opening auction")
    if receipt is None or receipt.available_at_ns > cutoff.value:
        return OpeningImbalanceEvidence("not_observed", session)

    if (receipt.dataset, receipt.symbol, receipt.auction_type) != (DATASET, symbol, "M"):
        raise ValueError("Expected an exact-symbol Arca core opening imbalance")
    if not (
        publication <= receipt.event_at_ns < opening
        and receipt.event_at_ns
        <= receipt.vendor_received_ns
        <= receipt.local_received_ns
        <= receipt.available_at_ns
    ):
        raise ValueError("Arca opening imbalance receipt clocks disagree")
    if (
        min(
            receipt.paired_quantity,
            receipt.total_imbalance_quantity,
            receipt.market_imbalance_quantity,
        )
        < 0
        or receipt.side not in ("ask", "bid", "none")
        or receipt.auction_status not in (0, 1, 2, 3)
        or receipt.freeze_status not in (0, 1)
    ):
        raise ValueError("Invalid Arca queue quantities or auction status")

    # The dataset changed all three quantity fields together on this session date.
    if session < REFERENCE_PRICE_START:
        basis, price = "indicative_match_price", receipt.indicative_match_price_nanos
    else:
        basis, price = "reference_price", receipt.reference_price_nanos
    if receipt.auction_status in (2, 3):
        return OpeningImbalanceEvidence("auction_not_expected", session, basis, receipt=receipt)
    if not 0 < price < UNDEFINED_PRICE:
        return OpeningImbalanceEvidence("basis_unavailable", session, basis, receipt=receipt)
    return OpeningImbalanceEvidence("observed", session, basis, Decimal(price).scaleb(-9), receipt)
