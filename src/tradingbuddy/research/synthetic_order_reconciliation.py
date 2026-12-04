"""Compare recovered synthetic execution state with a separate account snapshot."""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from buddycore.accounting import CashCredit, WholeShares
from buddycore.contracts import NonnegativeDecimal, PositiveDecimal, Record, utc
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal


class SyntheticOpenOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    client_order_id: str
    side: Literal["buy", "sell"]
    remaining_shares: WholeShares
    limit_price: PositiveDecimal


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


def amounts_by_settlement(credits):
    pending = defaultdict(Decimal)
    for credit in credits:
        pending[credit.settles_on] += credit.amount
    return dict(pending)


def snapshot_differences(snapshot, wallet, orders):
    expected_orders = tuple(
        SyntheticOpenOrder(
            client_order_id=order.intent.client_order_id,
            side=order.intent.side,
            remaining_shares=int(order.remaining),
            limit_price=order.intent.price_constraint,
        )
        for order in orders
        if order.status == "open"
    )
    comparisons = {
        "session_date_mismatch": (snapshot.session_date, wallet.cash.session_date),
        "holdings_mismatch": (snapshot.held_shares, wallet.shares),
        "settled_cash_mismatch": (snapshot.settled_cash, wallet.cash.settled_cash),
        "reserved_cash_mismatch": (
            snapshot.reserved_cash,
            sum((order.reserved_cash for order in orders), Decimal(0)),
        ),
        "pending_sale_credits_mismatch": (
            amounts_by_settlement(snapshot.pending_sale_credits),
            amounts_by_settlement(wallet.cash.pending),
        ),
        "open_orders_mismatch": (snapshot.open_orders, expected_orders),
    }
    return tuple(
        reason for reason, (reported, expected) in comparisons.items() if reported != expected
    )


def reconcile_recovered_order(
    journal: SyntheticOrderJournal,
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
    if not snapshot.complete:
        return RecoveryCheck(False, False, ("snapshot_incomplete",))
    if cutoff - snapshot.event_time > max_snapshot_age:
        return RecoveryCheck(False, False, ("snapshot_stale",))

    try:
        reported_time, current = journal.replay_at(snapshot.event_time, cutoff)
    except (OSError, sqlite3.Error, ValueError):
        return RecoveryCheck(False, False, ("journal_unavailable",))
    wallet, orders, _ = reported_time
    reasons = snapshot_differences(snapshot, wallet, orders)
    if reported_time != current:
        reasons += ("journal_advanced_after_snapshot",)
    if reasons:
        return RecoveryCheck(False, False, reasons)
    if any(order.status == "open" for order in orders):
        return RecoveryCheck(True, False, ("open_order_present",))
    if any(order.status == "planned" for order in orders):
        return RecoveryCheck(True, False, ("plan_unresolved",))
    return RecoveryCheck(True, True)
