"""Screen observed whole-share purchases around a classified disposition."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import StringConstraints, model_validator

from buddycore.accounting import WholeShares
from buddycore.contracts import Fill, Record, utc
from buddycore.ledger import Posting

NEW_YORK = ZoneInfo("America/New_York")
REVIEW_DAYS = timedelta(days=30)
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
LossClassification = Literal["loss", "nonloss", "unknown"]
WindowEvidence = Literal[
    "not_applicable", "loss_unresolved", "window_open", "history_unverified", "covered"
]


def whole_fill_shares(fill: Fill) -> int:
    if fill.quantity != fill.quantity.to_integral_value():
        raise ValueError("Wash-sale lot evidence requires a whole-share fill")
    return int(fill.quantity)


class TradeLotRecord(Record):
    account_id: Identifier
    instrument_id: Identifier
    session_date: date
    acquisition_id: Identifier
    shares: WholeShares

    @model_validator(mode="after")
    def check_trade_date(self) -> "TradeLotRecord":
        if self.event_time.astimezone(NEW_YORK).date() != self.session_date:
            raise ValueError("Trade date disagrees with the New York event date")
        return self


class LotPurchase(TradeLotRecord):
    """One purchase lot with a stable identity in the account and instrument."""

    @classmethod
    def from_posting(
        cls, posting: Posting, *, account_id: str, instrument_id: str
    ) -> "LotPurchase":
        if posting.intent.side != "buy":
            raise ValueError("A purchase lot requires a buy posting")
        fill = posting.fill
        return cls(
            account_id=account_id,
            instrument_id=instrument_id,
            acquisition_id=fill.fill_id,
            event_time=fill.event_time,
            available_at=fill.available_at,
            session_date=fill.session_date,
            shares=whole_fill_shares(fill),
        )


class ClassifiedDisposition(TradeLotRecord):
    disposition_id: Identifier
    loss_classification: LossClassification

    @classmethod
    def from_posting(
        cls,
        posting: Posting,
        *,
        lot: LotPurchase,
        account_id: str,
        instrument_id: str,
        loss_classification: LossClassification,
        classification_available_at: datetime,
    ) -> "ClassifiedDisposition":
        if posting.intent.side != "sell":
            raise ValueError("A disposition requires a sell posting")
        fill = posting.fill
        shares = whole_fill_shares(fill)
        if (
            (account_id, instrument_id) != (lot.account_id, lot.instrument_id)
            or fill.event_time < lot.event_time
            or shares > lot.shares
        ):
            raise ValueError("Sell posting disagrees with the supplied purchase lot")
        return cls(
            disposition_id=fill.fill_id,
            acquisition_id=lot.acquisition_id,
            account_id=account_id,
            instrument_id=instrument_id,
            event_time=fill.event_time,
            session_date=fill.session_date,
            available_at=max(fill.available_at, lot.available_at, utc(classification_available_at)),
            shares=shares,
            loss_classification=loss_classification,
        )


class PurchaseHistoryCoverage(Record):
    account_id: Identifier
    instrument_id: Identifier
    first_trade_date: date
    last_trade_date: date

    @model_validator(mode="after")
    def check_closed_window(self) -> "PurchaseHistoryCoverage":
        if (
            not self.first_trade_date
            <= self.last_trade_date
            < self.event_time.astimezone(NEW_YORK).date()
        ):
            raise ValueError("Purchase history coverage must span completed New York dates")
        return self


@dataclass(frozen=True)
class PurchaseReviewFlag:
    acquisition_id: str
    trade_date: date
    shares_to_review: int


@dataclass(frozen=True)
class WashSaleReview:
    disposition_id: str
    loss_classification: LossClassification
    window_start: date
    window_end: date
    history_evidence: WindowEvidence
    purchases: tuple[PurchaseReviewFlag, ...] = ()


def review_wash_sale_window(
    disposition: ClassifiedDisposition,
    purchases: Iterable[LotPurchase],
    *,
    as_of: datetime,
    coverage: PurchaseHistoryCoverage | None = None,
) -> WashSaleReview | None:
    """Flag observable same-account, same-instrument purchases for lot review."""
    cutoff = utc(as_of)
    if disposition.available_at > cutoff:
        return None

    start = disposition.session_date - REVIEW_DAYS
    end = disposition.session_date + REVIEW_DAYS
    scope = (disposition.account_id, disposition.instrument_id)
    evidence: WindowEvidence
    if disposition.loss_classification == "unknown":
        evidence = "loss_unresolved"
    elif disposition.loss_classification == "nonloss":
        evidence = "not_applicable"
    else:
        if cutoff.astimezone(NEW_YORK).date() <= end:
            evidence = "window_open"
        elif (
            coverage is not None
            and coverage.available_at <= cutoff
            and (coverage.account_id, coverage.instrument_id) == scope
            and coverage.first_trade_date <= start <= end <= coverage.last_trade_date
        ):
            evidence = "covered"
        else:
            evidence = "history_unverified"

    if disposition.loss_classification != "loss":
        return WashSaleReview(
            disposition.disposition_id, disposition.loss_classification, start, end, evidence
        )

    observed: dict[str, LotPurchase] = {}
    for purchase in purchases:
        if purchase.available_at > cutoff or (purchase.account_id, purchase.instrument_id) != scope:
            continue
        previous = observed.setdefault(purchase.acquisition_id, purchase)
        if previous != purchase:
            raise ValueError("Conflicting purchase lot evidence")

    sold_lot = observed.get(disposition.acquisition_id)
    if sold_lot is not None and (
        sold_lot.event_time > disposition.event_time or sold_lot.shares < disposition.shares
    ):
        raise ValueError("Disposition disagrees with the original purchase lot")
    flags = []
    for purchase in sorted(observed.values(), key=lambda lot: (lot.event_time, lot.acquisition_id)):
        if not start <= purchase.session_date <= end:
            continue
        shares = purchase.shares
        if purchase.acquisition_id == disposition.acquisition_id:
            shares -= disposition.shares
        if shares:
            flags.append(PurchaseReviewFlag(purchase.acquisition_id, purchase.session_date, shares))
    return WashSaleReview(
        disposition.disposition_id,
        disposition.loss_classification,
        start,
        end,
        evidence,
        tuple(flags),
    )
