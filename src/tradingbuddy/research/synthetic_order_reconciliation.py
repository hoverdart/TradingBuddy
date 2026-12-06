"""Compare recovered synthetic execution state with a separate account snapshot."""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from buddycore.accounting import CashAccount, CashCredit, WholeShares
from buddycore.confirmed_cash import ConfirmationRequiredCashAccount
from buddycore.contracts import NonnegativeDecimal, PositiveDecimal, Record, utc
from tradingbuddy.research.distribution_rehearsal import EASTERN
from tradingbuddy.research.limit_rehearsal import BrokerOrderID
from tradingbuddy.research.synthetic_order_journal import (
    OrderJournalEvidence,
    SyntheticOrderJournal,
)


class SyntheticOpenOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    client_order_id: str
    side: Literal["buy", "sell"]
    remaining_shares: WholeShares
    limit_price: PositiveDecimal
    broker_order_id: BrokerOrderID | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class SyntheticAccountSnapshot(Record):
    run_id: str
    complete: Annotated[bool, Field(strict=True)]
    symbol: Literal["SYNTHETIC_SPY"] = "SYNTHETIC_SPY"
    held_shares: Annotated[int, Field(strict=True, ge=0)]
    settled_cash: NonnegativeDecimal
    reserved_cash: NonnegativeDecimal
    pending_sale_credits: tuple[CashCredit, ...]
    open_orders: tuple[SyntheticOpenOrder, ...]


@dataclass(frozen=True)
class RecoveryCheck:
    reconciled: bool
    ready_for_new_decision: bool
    reasons: tuple[str, ...] = ()
    decision_cash: CashAccount | None = None


def amounts_by_settlement(credits):
    pending = defaultdict(Decimal)
    for credit in credits:
        pending[credit.settles_on] += credit.amount
    return dict(pending)


def settlement_confirmed_cash(
    cash: CashAccount, day: date, reported_credits: tuple[CashCredit, ...]
) -> CashAccount:
    if day < cash.session_date:
        return cash
    reported_dates = {credit.settles_on for credit in reported_credits}
    released = {credit.settles_on for credit in cash.pending if credit.settles_on <= day}
    released.difference_update(reported_dates)
    return ConfirmationRequiredCashAccount(
        session_date=day,
        settled_cash=cash.settled_cash
        + sum(credit.amount for credit in cash.pending if credit.settles_on in released),
        pending=tuple(credit for credit in cash.pending if credit.settles_on not in released),
        position=cash.position,
        settlement_requires_confirmation=True,
    )


def snapshot_differences(snapshot, cash, orders):
    expected_orders = tuple(
        SyntheticOpenOrder(
            client_order_id=order.intent.client_order_id,
            side=order.intent.side,
            remaining_shares=int(order.remaining),
            limit_price=order.intent.price_constraint,
            broker_order_id=order.broker_order_id,
        )
        for order in orders
        if order.status == "open"
    )
    comparisons = {
        "session_date_mismatch": (snapshot.session_date, cash.session_date),
        "holdings_mismatch": (snapshot.held_shares, cash.position.shares if cash.position else 0),
        "settled_cash_mismatch": (snapshot.settled_cash, cash.settled_cash),
        "reserved_cash_mismatch": (
            snapshot.reserved_cash,
            sum((order.reserved_cash for order in orders), Decimal(0)),
        ),
        "pending_sale_credits_mismatch": (
            amounts_by_settlement(snapshot.pending_sale_credits),
            amounts_by_settlement(cash.pending),
        ),
        "open_orders_mismatch": (snapshot.open_orders, expected_orders),
    }
    return tuple(
        reason for reason, (reported, expected) in comparisons.items() if reported != expected
    )


def reconcile_recovered_order(
    journal: SyntheticOrderJournal | OrderJournalEvidence,
    snapshot: SyntheticAccountSnapshot | None,
    *,
    as_of: datetime,
    max_snapshot_age: timedelta,
) -> RecoveryCheck:
    cutoff = utc(as_of)
    if max_snapshot_age <= timedelta(0):
        raise ValueError("The synthetic snapshot age limit must be positive")
    if snapshot is None or snapshot.available_at > cutoff:
        return RecoveryCheck(False, False, ("snapshot_unavailable",))
    if snapshot.run_id != journal.run_id:
        return RecoveryCheck(False, False, ("snapshot_run_mismatch",))
    snapshot_day = snapshot.event_time.astimezone(EASTERN).date()
    if snapshot.session_date != snapshot_day:
        return RecoveryCheck(False, False, ("session_date_mismatch",))
    if not snapshot.complete:
        return RecoveryCheck(False, False, ("snapshot_incomplete",))
    if cutoff - snapshot.event_time > max_snapshot_age:
        return RecoveryCheck(False, False, ("snapshot_stale",))

    try:
        evidence = (
            journal.evidence_at(cutoff) if isinstance(journal, SyntheticOrderJournal) else journal
        )
        if evidence.conflict is not None and evidence.conflict.available_at_utc <= cutoff:
            return RecoveryCheck(False, False, ("order_receipt_conflict",))
        reported_time, current = evidence.replay_at(snapshot.event_time, cutoff)
    except (OSError, sqlite3.Error, ValueError):
        return RecoveryCheck(False, False, ("journal_unavailable",))
    wallet, orders, _ = reported_time
    confirmed_cash = settlement_confirmed_cash(
        wallet.cash, snapshot_day, snapshot.pending_sale_credits
    )
    reasons = snapshot_differences(snapshot, confirmed_cash, orders)
    if reported_time != current:
        reasons += ("journal_advanced_after_snapshot",)
    if reasons:
        return RecoveryCheck(False, False, reasons)
    if any(order.status == "open" for order in orders):
        return RecoveryCheck(True, False, ("open_order_present",))
    if any(order.status == "planned" for order in orders):
        return RecoveryCheck(True, False, ("plan_unresolved",))
    return RecoveryCheck(True, True, decision_cash=confirmed_cash)
