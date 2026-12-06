"""Compare recovered synthetic execution state with a separate account snapshot."""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class SyntheticSaleSettlement(Record):
    fill_id: BrokerOrderID
    broker_order_id: BrokerOrderID
    settles_on: date
    net_amount: NonnegativeDecimal


class SyntheticAccountSnapshot(Record):
    run_id: str
    complete: Annotated[bool, Field(strict=True)]
    symbol: Literal["SYNTHETIC_SPY"] = "SYNTHETIC_SPY"
    held_shares: Annotated[int, Field(strict=True, ge=0)]
    settled_cash: NonnegativeDecimal
    reserved_cash: NonnegativeDecimal
    pending_sale_credits: tuple[CashCredit, ...]
    open_orders: tuple[SyntheticOpenOrder, ...]
    sale_settlements: tuple[SyntheticSaleSettlement, ...] = Field(
        default=(), exclude_if=lambda receipts: not receipts
    )

    @model_validator(mode="after")
    def check_settlement_clocks(self):
        if any(
            item.event_time > self.event_time or item.available_at > self.available_at
            for item in self.sale_settlements
        ):
            raise ValueError("Sale settlement evidence is later than the account snapshot")
        return self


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


def cash_from_sale_receipts(evidence, snapshot, cash, orders, fills):
    """Release only the dated credits linked to verified sell fills in this journal."""
    if not evidence.fixture.require_settlement_receipts:
        if snapshot.sale_settlements:
            raise ValueError("The journal does not require exact sale settlement receipts")
        return settlement_confirmed_cash(cash, snapshot.session_date, snapshot.pending_sale_credits)

    snapshot.check_settlement_clocks()
    due = evidence.fixture.settles_on
    sale_orders = {order.broker_order_id for order in orders if order.intent.side == "sell"}
    sale_fills = {fill.fill_id: fill for fill in fills if fill.broker_order_id in sale_orders}
    pending = list(cash.pending)
    settled = cash.settled_cash
    seen = set()
    for receipt in snapshot.sale_settlements:
        fill = sale_fills.get(receipt.fill_id)
        release_day = receipt.event_time.astimezone(EASTERN).date()
        if (
            fill is None
            or receipt.fill_id in seen
            or receipt.broker_order_id != fill.broker_order_id
            or receipt.net_amount != fill.price * fill.quantity - fill.fees
            or receipt.settles_on != due
            or release_day < due
            or receipt.session_date not in (None, release_day)
            or receipt.event_time <= fill.event_time
        ):
            raise ValueError("Sale settlement does not match a due broker sell fill")
        seen.add(receipt.fill_id)
        pending.remove(CashCredit(settles_on=due, amount=receipt.net_amount))
        settled += receipt.net_amount
    return ConfirmationRequiredCashAccount(
        session_date=max(cash.session_date, snapshot.session_date),
        settled_cash=settled,
        pending=tuple(pending),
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
    wallet, orders, fills = reported_time
    if any(order.cancellation_fills_incomplete for order in orders):
        return RecoveryCheck(False, False, ("cancellation_fills_incomplete",))
    try:
        confirmed_cash = cash_from_sale_receipts(evidence, snapshot, wallet.cash, orders, fills)
    except ValueError:
        return RecoveryCheck(False, False, ("sale_settlement_receipt_mismatch",))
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
