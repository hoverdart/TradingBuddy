from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.accounting import CashAccount, Position
from tradingbuddy.research.distribution_rehearsal import (
    ClosingHolding,
    DistributionBooking,
    DistributionNotice,
    DistributionPayment,
    rehearse_distribution,
)

DEC5 = date(2019, 12, 5)
EX_DATE = date(2019, 12, 6)
PAYABLE = date(2019, 12, 9)
SETTLEMENT = date(2019, 12, 10)
OPENING_CHECK = datetime(2019, 12, 9, 14, 32, tzinfo=UTC)
PAYMENT_SEEN = OPENING_CHECK + timedelta(minutes=4)
PRIOR_CLOSE = datetime(2019, 12, 5, 21, tzinfo=UTC)
SYMBOL = "SYNTHETIC_SPY"


def holding(shares=4):
    return ClosingHolding(
        event_time=PRIOR_CLOSE,
        available_at=PRIOR_CLOSE,
        session_date=DEC5,
        shares=shares,
    )


def notice(available=PRIOR_CLOSE, *, cash_per_share="1.25", payable_on=PAYABLE):
    return DistributionNotice(
        event_time=available,
        available_at=available,
        distribution_id="cash-fixture-1",
        ex_date=EX_DATE,
        payable_on=payable_on,
        cash_per_share=cash_per_share,
    )


def payment(
    event=PAYMENT_SEEN - timedelta(minutes=1),
    received=PAYMENT_SEEN,
    amount="5.00",
    *,
    booking_id=None,
):
    return DistributionPayment(
        event_time=event,
        available_at=received,
        distribution_id="cash-fixture-1",
        receipt_id="synthetic-credit-1",
        amount=amount,
        booking_id=booking_id,
    )


def test_opening_cannot_spend_dividend_receivable_or_pending_sale_proceeds():
    opening = CashAccount(
        session_date=DEC5, settled_cash=20, position=Position(symbol=SYMBOL, shares=4)
    )
    after_sale = opening.advance(EX_DATE).sell(SYMBOL, 4, Decimal(20), Decimal(0), SETTLEMENT)
    assert after_sale.position is None
    wallet = after_sale.advance(PAYABLE)
    assert wallet.settled_cash == 20 and wallet.pending[0].amount == 80
    inputs = {"closing_holding": holding(), "notices": [notice()], "payment": payment()}
    at_open = rehearse_distribution(OPENING_CHECK, **inputs)
    assert at_open.status == "awaiting_payment"
    assert at_open.entitlement_shares == 4 and at_open.receivable == Decimal(5)
    assert at_open.credit is None
    with pytest.raises(ValueError, match="settled cash"):
        wallet.buy(SYMBOL, 1, Decimal(25), Decimal(0))

    received = rehearse_distribution(PAYMENT_SEEN, **inputs)
    assert received == rehearse_distribution(PAYMENT_SEEN, **inputs)
    assert received.status == "credited" and received.receivable == 0
    assert received.credit.available_at == PAYMENT_SEEN
    assert received.credit.receipt_id == "synthetic-credit-1"
    credited = wallet.model_copy(
        update={"settled_cash": wallet.settled_cash + received.credit.amount}
    )
    bought = credited.buy(SYMBOL, 1, Decimal(25), Decimal(0))
    assert bought.settled_cash == 0 and bought.pending == wallet.pending
    settled = bought.advance(SETTLEMENT)
    assert settled.settled_cash == 80 and not settled.pending


def test_later_terms_reconcile_a_payment_without_backdating_the_credit():
    original = notice(cash_per_share="1.00")
    correction = notice(PAYMENT_SEEN + timedelta(minutes=1), cash_per_share="1.25")
    later_revision = notice(PAYMENT_SEEN + timedelta(minutes=2), cash_per_share="1.50")
    inputs = {
        "closing_holding": holding(),
        "notices": [later_revision, correction, original, original],
        "payment": payment(),
    }
    before = rehearse_distribution(PAYMENT_SEEN, **inputs)
    assert before.status == "payment_unreconciled" and before.receivable == 4
    assert before.credit is None
    after = rehearse_distribution(correction.available_at, **inputs)
    assert after.status == "credited" and after.credit.amount == 5
    assert after.credit.available_at == correction.available_at
    revised = rehearse_distribution(later_revision.available_at, **inputs)
    assert revised.status == "credited_terms_changed"
    assert revised.receivable == 0 and revised.credit == after.credit


def test_entitlement_requires_the_preceding_close_and_visible_terms():
    late_notice = notice(OPENING_CHECK + timedelta(microseconds=1))
    inputs = {"closing_holding": holding(), "notices": [late_notice]}
    assert rehearse_distribution(OPENING_CHECK, **inputs).status == "awaiting_notice"
    assert rehearse_distribution(late_notice.available_at, **inputs).receivable == 5

    assert (
        rehearse_distribution(PAYMENT_SEEN, closing_holding=holding(0), notices=[notice()]).status
        == "no_entitlement"
    )
    with pytest.raises(ValueError, match="preceding exchange close"):
        rehearse_distribution(
            OPENING_CHECK,
            closing_holding=holding().model_copy(update={"session_date": EX_DATE}),
            notices=[notice()],
        )


def test_equal_time_corrections_and_premature_payment_are_not_spendable():
    with pytest.raises(ValueError, match="versions share a receipt time"):
        rehearse_distribution(
            OPENING_CHECK,
            closing_holding=holding(),
            notices=[notice(), notice(cash_per_share="1.10")],
        )
    early = datetime(2019, 12, 6, 21, tzinfo=UTC)
    result = rehearse_distribution(
        PAYMENT_SEEN, closing_holding=holding(), notices=[notice()], payment=payment(event=early)
    )
    assert result.status == "payment_unreconciled" and result.credit is None


def test_confirmation_can_arrive_ahead_of_its_booking_receipt():
    booking_seen = PAYMENT_SEEN + timedelta(microseconds=1)
    booking = DistributionBooking(
        event_time=OPENING_CHECK,
        available_at=booking_seen,
        distribution_id="cash-fixture-1",
        booking_id="fixture-active-dividend",
        amount="5.00",
    )
    inputs = {
        "closing_holding": holding(),
        "notices": [notice()],
        "payment": payment(booking_id=booking.booking_id),
        "booking": booking,
    }
    before = rehearse_distribution(PAYMENT_SEEN, **inputs)
    assert before.status == "awaiting_booking"
    assert before.credit is None and before.receivable == 5
    after = rehearse_distribution(booking_seen, **inputs)
    assert after.status == "credited"
    assert after.credit.available_at == booking_seen
    assert after.credit.booking_id == booking.booking_id

    for unrelated in (
        payment(booking_id="different-booking"),
        payment(amount="4.99", booking_id=booking.booking_id),
        payment(event=OPENING_CHECK - timedelta(microseconds=1), booking_id=booking.booking_id),
    ):
        wrong = rehearse_distribution(booking_seen, **{**inputs, "payment": unrelated})
        assert wrong.status == "payment_unreconciled"
        assert wrong.credit is None and wrong.receivable == 5
