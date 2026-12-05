"""Rehearse standard cash-distribution entitlements and receipts with synthetic evidence."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from buddycore.contracts import PositiveDecimal, Record, utc
from tradingbuddy.data.calendar import schedule

EASTERN = ZoneInfo("America/New_York")
ZERO = Decimal(0)


class SyntheticDistributionRecord(Record):
    symbol: Literal["SYNTHETIC_SPY"] = "SYNTHETIC_SPY"


class ClosingHolding(SyntheticDistributionRecord):
    shares: Annotated[int, Field(strict=True, ge=0)]


class DistributionNotice(SyntheticDistributionRecord):
    distribution_id: str
    ex_date: date
    payable_on: date
    cash_per_share: PositiveDecimal


class DistributionPayment(SyntheticDistributionRecord):
    distribution_id: str
    receipt_id: str
    amount: PositiveDecimal
    booking_id: Annotated[str, Field(min_length=1)] | None = None


class DistributionBooking(SyntheticDistributionRecord):
    distribution_id: str
    booking_id: Annotated[str, Field(min_length=1)]
    amount: PositiveDecimal


@dataclass(frozen=True)
class MatchedCredit:
    receipt_id: str
    available_at: datetime
    amount: Decimal
    booking_id: str | None = None


@dataclass(frozen=True)
class DistributionState:
    status: str
    entitlement_shares: int | None = None
    receivable: Decimal = ZERO
    credit: MatchedCredit | None = None


def entitlement_session(ex_date):
    calendar = schedule((ex_date - timedelta(days=14)).isoformat(), ex_date.isoformat())
    if len(calendar) < 2 or calendar.index[-1].date() != ex_date:
        raise ValueError("A standard distribution ex-date must be an exchange session")
    prior = calendar.iloc[-2]
    return prior.name.date(), utc(prior.close), utc(calendar.iloc[-1].open)


def visible_terms(notices, as_of):
    observed = sorted(
        {notice for notice in notices if notice.available_at <= as_of},
        key=lambda notice: notice.available_at,
    )
    if len({(notice.distribution_id, notice.ex_date) for notice in observed}) > 1:
        raise ValueError("Use one synthetic distribution identity and ex-date")
    if any(notice.payable_on < notice.ex_date for notice in observed):
        raise ValueError("Distribution payable date precedes its ex-date")
    if any(first.available_at == second.available_at for first, second in pairwise(observed)):
        raise ValueError("Conflicting distribution versions share a receipt time")
    return observed


def matching_time(terms, receipt, quantity, earliest):
    recorded_on = receipt.event_time.astimezone(EASTERN).date()
    for index, notice in enumerate(terms):
        available = max(earliest, receipt.available_at, notice.available_at)
        if index + 1 < len(terms) and terms[index + 1].available_at <= available:
            continue
        if recorded_on >= notice.payable_on and receipt.amount == quantity * notice.cash_per_share:
            return available
    return None


def rehearse_distribution(
    cutoff: datetime,
    *,
    closing_holding: ClosingHolding | None,
    notices: Sequence[DistributionNotice],
    payment: DistributionPayment | None = None,
    booking: DistributionBooking | None = None,
) -> DistributionState:
    """Project one distribution from immutable inputs at an explicit observation cutoff."""
    cutoff = utc(cutoff)
    terms = visible_terms(notices, cutoff)
    if not terms:
        return DistributionState("awaiting_notice")
    latest = terms[-1]
    prior_date, prior_close, ex_open = entitlement_session(latest.ex_date)
    if cutoff < ex_open:
        return DistributionState("before_ex_date")
    if closing_holding is None or closing_holding.available_at > cutoff:
        return DistributionState("awaiting_prior_close_holding")
    if closing_holding.session_date != prior_date or closing_holding.event_time != prior_close:
        raise ValueError("Distribution requires the holding at the preceding exchange close")
    quantity = closing_holding.shares
    expected = quantity * latest.cash_per_share
    earliest = max(ex_open, closing_holding.available_at)
    visible_payment = payment if payment is not None and payment.available_at <= cutoff else None
    visible_booking = booking if booking is not None and booking.available_at <= cutoff else None
    if any(
        receipt is not None and receipt.distribution_id != latest.distribution_id
        for receipt in (visible_payment, visible_booking)
    ):
        raise ValueError("Broker receipt refers to a different distribution")
    if visible_booking is not None:
        matched = matching_time(terms, visible_booking, quantity, earliest)
        if matched is None:
            return DistributionState("payment_unreconciled", quantity, expected)
        if visible_payment is None:
            return DistributionState("awaiting_balance_confirmation", quantity, expected)
        if (
            visible_payment.booking_id != visible_booking.booking_id
            or visible_payment.amount != visible_booking.amount
            or visible_payment.event_time < visible_booking.event_time
        ):
            return DistributionState("payment_unreconciled", quantity, expected)
        earliest = matched
    elif visible_payment is None:
        return DistributionState(
            "awaiting_payment" if expected else "no_entitlement", quantity, expected
        )
    elif visible_payment.booking_id is not None:
        return DistributionState("awaiting_booking", quantity, expected)

    available = matching_time(terms, visible_payment, quantity, earliest)
    if available is None:
        return DistributionState("payment_unreconciled", quantity, expected)
    credit = MatchedCredit(
        visible_payment.receipt_id, available, visible_payment.amount, visible_payment.booking_id
    )
    payout = visible_booking or visible_payment
    paid_on = payout.event_time.astimezone(EASTERN).date()
    status = (
        "credited"
        if expected == credit.amount and paid_on >= latest.payable_on
        else "credited_terms_changed"
    )
    return DistributionState(status, quantity, credit=credit)
