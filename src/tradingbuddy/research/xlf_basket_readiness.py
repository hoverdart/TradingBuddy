"""Check receipt and source coverage before forming a research basket value."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from buddycore.contracts import Record, UTCDateTime, utc
from tradingbuddy.data.calendar import schedule

ReferenceKind = Literal[
    "holdings", "shares_outstanding", "futures_position", "money_market_nav", "cash_and_margin"
]
ReferenceBasis = Literal[
    "fund_disclosure", "published_transaction_nav", "creation_unit_basket", "shadow_nav", "inferred"
]
REFERENCES: tuple[ReferenceKind, ...] = (
    "holdings",
    "shares_outstanding",
    "futures_position",
    "money_market_nav",
    "cash_and_margin",
)
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
EASTERN = ZoneInfo("America/New_York")


class BasketQuoteEvidence(Record):
    symbol: str
    feed: str
    basis: Literal["local_receipt", "vendor_timestamp", "delayed_reference"]
    received_at: UTCDateTime | None = None
    source_sha256: Digest
    bid: Decimal
    ask: Decimal

    @model_validator(mode="after")
    def receipt_order(self) -> "BasketQuoteEvidence":
        if self.basis == "local_receipt" and self.received_at is None:
            raise ValueError("A local quote observation needs its receipt timestamp")
        if self.received_at is not None and not (
            self.event_time <= self.received_at <= self.available_at
        ):
            raise ValueError("Expected quote event, receipt and availability in time order")
        return self


class BasketReferenceEvidence(Record):
    kind: ReferenceKind
    basis: ReferenceBasis | None = None
    effective_date: date
    verified: bool
    source_sha256: Digest


@dataclass(frozen=True)
class BasketReadiness:
    ready: bool
    blockers: tuple[tuple[str, str], ...]


def quote_issue(quotes, cutoff, session, max_quote_age):
    if not quotes:
        return "no_visible_quote"
    stamp = max(item.event_time for item in quotes)
    latest = [item for item in quotes if item.event_time == stamp]
    quote = latest[0]
    if any(
        (item.bid, item.ask, item.basis, item.session_date)
        != (quote.bid, quote.ask, quote.basis, quote.session_date)
        for item in latest[1:]
    ):
        return "conflicting_latest_quotes"
    if quote.basis != "local_receipt":
        return "decision_time_quote_unverified"
    if quote.session_date != session:
        return "quote_session_mismatch"
    if cutoff - stamp > max_quote_age:
        return "stale_quote"
    if not 0 < quote.bid <= quote.ask:
        return "invalid_quote"
    return None


def reference_issue(receipts, kind, expected_date):
    if not receipts:
        return "no_visible_reference"
    expected_basis = (
        "published_transaction_nav" if kind == "money_market_nav" else "fund_disclosure"
    )
    eligible = [item for item in receipts if item.basis == expected_basis]
    if not eligible:
        return "reference_basis_mismatch"
    received = max(item.available_at for item in eligible)
    latest = [item for item in eligible if item.available_at == received]
    if any(item != latest[0] for item in latest[1:]):
        return "conflicting_references"
    if latest[0].effective_date != expected_date:
        return "reference_date_mismatch"
    if not latest[0].verified:
        return "reference_unverified"
    return None


def check_basket_readiness(
    *,
    equities: tuple[str, ...],
    equity_feed: str,
    futures_contract: str,
    futures_feed: str,
    fx_feed: str,
    quotes: Iterable[BasketQuoteEvidence],
    references: Iterable[BasketReferenceEvidence],
    as_of: datetime,
    max_quote_age: timedelta,
) -> BasketReadiness:
    """Require one declared quote source per instrument and dated issuer references."""
    cutoff = utc(as_of)
    instruments = (*equities, "XLF", futures_contract, "GBP/USD")
    feeds = (equity_feed, futures_feed, fx_feed)
    if (
        not equities
        or len(set(instruments)) != len(instruments)
        or not all(value.strip() for value in (*instruments, *feeds))
        or max_quote_age <= timedelta(0)
    ):
        raise ValueError("Expected distinct instruments, declared feeds and a positive quote age")
    session = cutoff.astimezone(EASTERN).date()
    calendar = schedule(str(session - timedelta(days=14)), str(session))
    if len(calendar) < 2 or calendar.index[-1].date() != session:
        raise ValueError("Basket readiness requires an exchange session")
    timing = calendar.iloc[-1]
    if not timing.open <= cutoff < timing.close:
        raise ValueError("Basket readiness requires a cutoff inside the regular session")
    previous_session = calendar.index[-2].date()
    allowed = {
        **dict.fromkeys((*equities, "XLF"), equity_feed),
        futures_contract: futures_feed,
        "GBP/USD": fx_feed,
    }

    visible_quotes = defaultdict(list)
    for quote in quotes:
        if quote.available_at <= cutoff and allowed.get(quote.symbol) == quote.feed:
            visible_quotes[quote.symbol].append(quote)
    visible_references = defaultdict(list)
    for receipt in references:
        if receipt.available_at <= cutoff:
            visible_references[receipt.kind].append(receipt)

    blockers = []
    for symbol in instruments:
        if issue := quote_issue(visible_quotes[symbol], cutoff, session, max_quote_age):
            blockers.append((symbol, issue))
    for kind in REFERENCES:
        if issue := reference_issue(visible_references[kind], kind, previous_session):
            blockers.append((kind, issue))
    return BasketReadiness(not blockers, tuple(blockers))
