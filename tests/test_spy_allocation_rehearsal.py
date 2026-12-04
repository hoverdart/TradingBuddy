from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from buddycore.accounting import CashAccount, CashCredit, Position
from buddycore.contracts import MarketObservation, Quote
from tradingbuddy.research.distribution_rehearsal import (
    ClosingHolding,
    DistributionNotice,
    DistributionPayment,
)
from tradingbuddy.research.spy_allocation_rehearsal import (
    SYMBOL,
    AllocationAccount,
    AllocationArm,
    AllocationTarget,
    DistributionEvidence,
    rehearse_spy_allocations,
)

OPENING = datetime(2027, 2, 1, 14, 32, tzinfo=UTC)
EXPIRY = OPENING + timedelta(seconds=5)
PRIOR_SESSION = date(2027, 1, 29)
SETTLEMENT = date(2027, 2, 2)
AFTER_MARK = OPENING + timedelta(seconds=1)
RECEIPT = OPENING - timedelta(seconds=2)


def observation(event, received, *, size=10, bid=99, ask=101):
    return MarketObservation(
        event_time=event,
        available_at=received,
        session_date=event.date(),
        instrument_id=SYMBOL,
        symbol=SYMBOL,
        feed="synthetic",
        exchange_timestamp=event,
        received_time=received,
        retrieval_time=received,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic-spy-quote",
        adjustment="raw",
        quote=Quote(timestamp=event, bid=bid, ask=ask, bid_size=size, ask_size=size),
    )


def arm(shares, cash, weight, *, pending=(), distribution=None, decision_at=OPENING):
    account = AllocationAccount(
        CashAccount(
            session_date=PRIOR_SESSION,
            settled_cash=cash,
            pending=pending,
            position=Position(symbol=SYMBOL, shares=shares) if shares else None,
        )
    )
    target = AllocationTarget(
        event_time=decision_at,
        available_at=decision_at,
        session_date=decision_at.date(),
        weight=weight,
    )
    return AllocationArm(account, target, distribution)


def exercise(arms, *, as_of=AFTER_MARK, size=10, later_quote=None):
    before = OPENING - timedelta(seconds=1)
    return rehearse_spy_allocations(
        arms,
        decision_at=OPENING,
        decision_quote=observation(before, OPENING, size=size),
        fill_quote=later_quote,
        as_of=as_of,
        expires_at=EXPIRY,
        max_quote_age=timedelta(seconds=2),
    )


def distribution(*, received):
    close = datetime(2027, 1, 28, 21, tzinfo=UTC)
    return DistributionEvidence(
        closing_holding=ClosingHolding(
            event_time=close, available_at=close, session_date=close.date(), shares=2
        ),
        notices=(
            DistributionNotice(
                event_time=close,
                available_at=close,
                distribution_id="fixture-distribution",
                ex_date=PRIOR_SESSION,
                payable_on=OPENING.date(),
                cash_per_share=10,
            ),
        ),
        payment=DistributionPayment(
            event_time=RECEIPT,
            available_at=received,
            distribution_id="fixture-distribution",
            receipt_id="fixture-payment",
            amount=20,
        ),
    )


def test_both_arms_use_the_same_cash_constraints_and_a_late_credit_cannot_fund_the_decision():
    pending = (CashCredit(amount=100, settles_on=SETTLEMENT),)
    arms = {
        "variable": arm(
            2, 81, "0.8", pending=pending, distribution=distribution(received=AFTER_MARK)
        ),
        "fixed": arm(2, 300, "0.5"),
    }
    later = observation(AFTER_MARK, AFTER_MARK)
    result = exercise(arms, later_quote=later)
    assert result["variable"].target_shares == 3
    assert result["variable"].status == "no_fundable_change"
    assert result["variable"].account.cash.settled_cash == 81
    assert result["fixed"].status == "target_met"
    assert result["fixed"].target_shares == 2

    arms["variable"] = replace(arms["variable"], distribution=distribution(received=RECEIPT))
    timely = exercise(arms, later_quote=later)
    variable = timely["variable"]
    assert variable.status == "filled" and variable.planned_delta == 1
    assert variable.account.shares == 3
    assert variable.account.cash.settled_cash == 0 and variable.account.cash.pending == pending
    assert variable.account.apply_credit(variable.account.credits[0]) == variable.account
    assert timely["fixed"] == result["fixed"]
    assert exercise(arms, later_quote=later) == timely


def test_different_sale_targets_can_collapse_to_the_same_fill_and_survive_expiry_replay():
    arms = {"variable": arm(5, 50, "0.4"), "fixed": arm(5, 50, "0.2")}
    later = observation(AFTER_MARK, AFTER_MARK, size=2)
    pending = exercise(arms, as_of=OPENING, size=2, later_quote=later)
    assert pending == exercise(arms, as_of=OPENING, size=2)
    assert {row.status for row in pending.values()} == {"execution_unavailable"}

    filled = exercise(arms, size=2, later_quote=later)
    assert [row.target_shares for row in filled.values()] == [2, 1]
    assert [row.planned_delta for row in filled.values()] == [-2, -2]
    for row in filled.values():
        assert row.account.cash.settled_cash == 50
        assert row.account.shares == 3
        assert row.account.cash.pending == (CashCredit(amount=198, settles_on=SETTLEMENT),)
        assert row.fill.available_at == AFTER_MARK
    assert exercise(arms, as_of=EXPIRY, size=2, later_quote=later) == filled

    inadequate = observation(AFTER_MARK, AFTER_MARK, size=1)
    expired = exercise(arms, as_of=EXPIRY, size=2, later_quote=inadequate)
    assert {row.status for row in expired.values()} == {"execution_expired"}
    assert all(row.account.shares == 5 and row.fill is None for row in expired.values())

    at_expiry = observation(EXPIRY, EXPIRY, size=2)
    assert exercise(arms, as_of=EXPIRY, size=2, later_quote=at_expiry) == expired


def test_late_target_and_unmatched_distribution_each_block_both_arms():
    fixed = arm(2, 400, "0.5")
    late = arm(2, 400, "0.8", decision_at=OPENING + timedelta(microseconds=1))
    rejected = exercise({"variable": late, "fixed": fixed})
    assert {row.status for row in rejected.values()} == {"decision_inputs_unavailable"}

    original = distribution(received=RECEIPT)
    wrong_amount = replace(
        original, payment=original.payment.model_copy(update={"amount": Decimal(15)})
    )
    rejected = exercise({"variable": arm(2, 400, "0.8", distribution=wrong_amount), "fixed": fixed})
    assert {row.status for row in rejected.values()} == {"distribution_unresolved"}
    assert all(row.account.cash.settled_cash == 400 for row in rejected.values())
