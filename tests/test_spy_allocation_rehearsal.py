from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.accounting import CashAccount, CashCredit, Position
from buddycore.contracts import Fill, MarketObservation, Quote
from tradingbuddy.research.distribution_rehearsal import (
    ClosingHolding,
    DistributionBooking,
    DistributionNotice,
    DistributionPayment,
)
from tradingbuddy.research.limit_rehearsal import OrderUpdate
from tradingbuddy.research.settlement_calendar import _PUBLISHED_DATES, PublishedSettlementDate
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


def arm(
    shares,
    cash,
    weight,
    *,
    pending=(),
    distribution=None,
    decision_at=OPENING,
    prior_session=PRIOR_SESSION,
):
    account = AllocationAccount(
        CashAccount(
            session_date=prior_session,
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


def exercise(arms, *, as_of=AFTER_MARK, size=10, later_quote=None, limit_evidence=None):
    before = OPENING - timedelta(seconds=1)
    return rehearse_spy_allocations(
        arms,
        decision_at=OPENING,
        decision_quote=observation(before, OPENING, size=size),
        fill_quote=later_quote,
        as_of=as_of,
        expires_at=EXPIRY,
        max_quote_age=timedelta(seconds=2),
        limit_evidence=limit_evidence,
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


def test_a_visible_dividend_booking_cannot_fund_a_buy_until_the_balance_confirms_it():
    original = distribution(received=OPENING)
    booking = DistributionBooking(
        event_time=RECEIPT - timedelta(seconds=1),
        available_at=RECEIPT,
        distribution_id=original.payment.distribution_id,
        booking_id="recorded-dividend",
        amount=20,
    )
    timely = original.payment.model_copy(update={"booking_id": booking.booking_id})
    late = timely.model_copy(update={"available_at": OPENING + timedelta(microseconds=1)})
    pending = (CashCredit(amount=100, settles_on=SETTLEMENT),)
    fixed = arm(2, 300, "0.5")
    later_quote = observation(AFTER_MARK, AFTER_MARK)

    def compare(confirmation):
        evidence = replace(original, booking=booking, payment=confirmation)
        variable = arm(2, 81, "0.8", pending=pending, distribution=evidence)
        return exercise({"variable": variable, "fixed": fixed}, later_quote=later_quote)

    assert compare(None) == compare(late)
    unconfirmed = compare(late)["variable"]
    assert unconfirmed.status == "no_fundable_change"
    assert unconfirmed.target_shares == 3 and unconfirmed.account.cash.settled_cash == 81

    confirmed = compare(timely)["variable"]
    assert confirmed.status == "filled" and confirmed.account.shares == 3
    assert confirmed.account.cash.settled_cash == 0 and confirmed.account.cash.pending == pending
    (credit,) = confirmed.account.credits
    assert credit.booking_id == booking.booking_id and credit.available_at == OPENING

    retry = replace(credit, receipt_id="later-balance-receipt", available_at=AFTER_MARK)
    assert confirmed.account.apply_credit(retry) == confirmed.account
    with pytest.raises(ValueError, match="Conflicting synthetic distribution booking amount"):
        confirmed.account.apply_credit(replace(retry, amount=Decimal(1)))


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


@pytest.mark.parametrize(
    "changes",
    [{"received_time": RECEIPT}, {"exchange_timestamp": RECEIPT}],
    ids=["receipt-before-event", "exchange-clock-mismatch"],
)
def test_invalid_decision_quote_blocks_spy_sizing_and_fills(changes):
    arms = {"variable": arm(0, 400, "0.8"), "fixed": arm(0, 400, "0.5")}
    decision = observation(OPENING - timedelta(seconds=1), OPENING)
    invalid = MarketObservation.model_validate(decision.model_dump() | changes)

    results = rehearse_spy_allocations(
        arms,
        decision_at=OPENING,
        decision_quote=invalid,
        fill_quote=observation(AFTER_MARK, AFTER_MARK),
        as_of=AFTER_MARK,
        expires_at=EXPIRY,
        max_quote_age=timedelta(seconds=2),
    )

    assert {result.status for result in results.values()} == {"decision_inputs_unavailable"}
    assert all(result.target_shares is None and result.fill is None for result in results.values())


def order_update(name, action, event_ms, receipt_ms, *, opening=OPENING):
    return OrderUpdate(
        event_id=f"{name}-{action}",
        client_order_id=f"synthetic-spy:{opening.date()}:{name}",
        action=action,
        event_time=opening + timedelta(milliseconds=event_ms),
        available_at=opening + timedelta(milliseconds=receipt_ms),
        session_date=opening.date(),
    )


def explicit_fill(name, *, shares, remaining, event_ms=300, receipt_ms=400, opening=OPENING):
    return Fill(
        fill_id=f"{name}-fill-{event_ms}",
        broker_order_id=f"synthetic-spy:{opening.date()}:{name}",
        symbol=SYMBOL,
        quantity=shares,
        price=100,
        fees=0,
        quote_at_decision=None,
        quote_at_submission=None,
        quote_at_fill=None,
        slippage=None,
        remaining_quantity=remaining,
        event_time=opening + timedelta(milliseconds=event_ms),
        available_at=opening + timedelta(milliseconds=receipt_ms),
        session_date=opening.date(),
    )


def test_partial_purchase_keeps_its_reservation_until_cancellation_is_visible():
    arms = {"variable": arm(0, 505, "1"), "fixed": arm(0, 505, "0")}
    activation = order_update("variable", "activate", 100, 100)
    fill = explicit_fill("variable", shares=1, remaining=3)
    cancellation = order_update("variable", "cancel", 2000, 2200)
    evidence = {"variable": [activation, fill, cancellation, fill], "fixed": []}

    before_fill = exercise(arms, size=4, as_of=fill.event_time, limit_evidence=evidence)
    open_order = before_fill["variable"]
    assert open_order.target_shares == 5 and open_order.planned_delta == 4
    assert open_order.status == "open" and open_order.reserved_cash == 404
    assert open_order.account.shares == 0 and not open_order.observed_fills
    assert before_fill["fixed"].status == "target_met"

    before_cancel = exercise(arms, size=4, as_of=cancellation.event_time, limit_evidence=evidence)
    partial = before_cancel["variable"]
    assert partial.status == "open" and partial.reserved_cash == 303
    assert partial.observed_fills == (fill,) and partial.account.cash.settled_cash == 405

    cancelled = exercise(arms, size=4, as_of=cancellation.available_at, limit_evidence=evidence)
    kept = cancelled["variable"]
    assert kept.status == "cancelled" and kept.order.remaining == 3
    assert kept.reserved_cash == 0
    assert kept.account.shares == 1 and kept.observed_fills == (fill,)
    assert kept.account.cash.settled_cash == 405
    assert exercise(arms, size=4, as_of=EXPIRY, limit_evidence=evidence) == cancelled

    late_ack = order_update("variable", "cancel", 2000, 5300)
    late_evidence = {"variable": [activation, fill, late_ack], "fixed": []}
    expired = exercise(arms, size=4, as_of=EXPIRY, limit_evidence=late_evidence)
    assert expired["variable"].status == "open" and expired["variable"].reserved_cash == 303
    acknowledged = exercise(arms, size=4, as_of=late_ack.available_at, limit_evidence=late_evidence)
    assert acknowledged == cancelled


def test_partial_sale_preserves_pending_proceeds_and_rejects_inconsistent_receipts():
    arms = {"variable": arm(5, 0, "0"), "fixed": arm(5, 0, "1")}
    activation = order_update("variable", "activate", 100, 100)
    fill = explicit_fill("variable", shares=1, remaining=2)
    cancellation = order_update("variable", "cancel", 2000, 2200)
    evidence = {"variable": [activation, fill, cancellation], "fixed": []}

    result = exercise(arms, size=3, as_of=EXPIRY, limit_evidence=evidence)
    sold = result["variable"]
    assert sold.status == "cancelled" and sold.account.shares == 4
    assert sold.account.cash.settled_cash == 0
    assert sold.account.cash.pending == (CashCredit(amount=100, settles_on=SETTLEMENT),)
    assert result["fixed"].account.shares == 5

    evidence["variable"].append(
        explicit_fill("variable", shares=1, remaining=1, event_ms=3000, receipt_ms=3100)
    )
    with pytest.raises(ValueError, match="Fill disagrees with the active instruction"):
        exercise(arms, size=3, as_of=EXPIRY, limit_evidence=evidence)


@pytest.mark.parametrize("use_limit_receipts", [False, True])
def test_both_spy_sale_paths_use_the_published_2019_settlement_date(use_limit_receipts):
    opening = datetime(2019, 7, 1, 13, 32, tzinfo=UTC)
    prior = date(2019, 6, 28)
    expiry = opening + timedelta(seconds=5)
    later = opening + timedelta(seconds=1)
    arms = {
        name: arm(5, 0, "0", prior_session=prior, decision_at=opening)
        for name in ("variable", "fixed")
    }
    limit_evidence = (
        {
            name: (
                order_update(name, "activate", 100, 100, opening=opening),
                explicit_fill(name, shares=1, remaining=1, opening=opening),
                order_update(name, "cancel", 1500, 2000, opening=opening),
            )
            for name in arms
        }
        if use_limit_receipts
        else None
    )
    result = rehearse_spy_allocations(
        arms,
        decision_at=opening,
        decision_quote=observation(opening, opening, size=2),
        fill_quote=None if use_limit_receipts else observation(later, later, size=2),
        as_of=expiry,
        expires_at=expiry,
        max_quote_age=timedelta(seconds=2),
        limit_evidence=limit_evidence,
        require_published_settlement=True,
    )
    for row in result.values():
        assert row.status == ("cancelled" if use_limit_receipts else "filled")
        assert row.account.shares == (4 if use_limit_receipts else 3)
        amount = 100 if use_limit_receipts else 198
        assert row.account.cash.pending == (CashCredit(amount=amount, settles_on=date(2019, 7, 3)),)
        assert row.settlement_notice.settles_on == date(2019, 7, 3)
        assert row.settlement_notice.available_at <= opening
        assert row.settlement_notice.source_url.endswith("#page=2")
        tomorrow = row.account.cash.advance(date(2019, 7, 2))
        assert tomorrow.settled_cash == 0
        assert tomorrow.pending == row.account.cash.pending
        assert tomorrow.advance(date(2019, 7, 3)).settled_cash == amount


def test_missing_or_late_sale_settlement_blocks_the_pair_and_preserves_buy_only_runs(monkeypatch):
    sale = arm(5, 0, "0")
    buy = arm(0, 505, "1")
    later_quote = observation(AFTER_MARK, AFTER_MARK)

    def run(arms, receipts=None):
        return rehearse_spy_allocations(
            arms,
            decision_at=OPENING,
            decision_quote=observation(OPENING, OPENING),
            fill_quote=later_quote if receipts is None else None,
            as_of=AFTER_MARK,
            expires_at=EXPIRY,
            max_quote_age=timedelta(seconds=2),
            limit_evidence=receipts,
            require_published_settlement=True,
        )

    arms = {"variable": sale, "fixed": buy}
    missing = run(arms)
    assert {row.status for row in missing.values()} == {"settlement_unresolved"}
    assert missing["variable"].account.shares == 5
    assert missing["fixed"].account.cash.settled_cash == 505
    assert all(row.planned_delta == 0 and row.settlement_notice is None for row in missing.values())
    notice = PublishedSettlementDate(SETTLEMENT, OPENING + timedelta(microseconds=1), "fixture")
    monkeypatch.setitem(_PUBLISHED_DATES, OPENING.date(), notice)
    assert run(arms) == missing
    with pytest.raises(ValueError, match="requires an eligible SPY instruction"):
        run(arms, {"variable": [order_update("variable", "activate", 100, 100)], "fixed": []})

    buy_only = run({"variable": buy, "fixed": buy})
    assert all(row.status == "filled" and row.account.shares == 5 for row in buy_only.values())
    monkeypatch.setitem(_PUBLISHED_DATES, OPENING.date(), replace(notice, available_at=OPENING))
    resolved = run(arms)
    assert all(row.status == "filled" for row in resolved.values())
    assert resolved["variable"].settlement_notice.available_at == OPENING
    assert resolved["fixed"].settlement_notice is None
