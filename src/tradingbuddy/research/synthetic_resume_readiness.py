"""Combine exchange and account evidence before an offline restart decision."""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

from buddycore.accounting import CashAccount
from buddycore.contracts import utc
from buddycore.halt import HaltJournal, HealthSample
from tradingbuddy.research.alpaca_trading_status import StatusReceipt, exchange_status_for_readiness
from tradingbuddy.research.distribution_rehearsal import EASTERN
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_order_reconciliation import (
    SyntheticAccountSnapshot,
    reconcile_recovered_order,
)


@dataclass(frozen=True)
class SyntheticResumeReadiness:
    allowed: bool
    reasons: tuple[str, ...]
    decision_cash: CashAccount | None = None


def check_synthetic_resume(
    order_journal: SyntheticOrderJournal,
    halt_journal: HaltJournal,
    decision_id: str,
    sample: HealthSample,
    exchange_receipts: Iterable[StatusReceipt],
    snapshot: SyntheticAccountSnapshot | None,
    *,
    feed: str,
    subscribed_at: pd.Timestamp,
    max_data_age: timedelta,
    max_heartbeat_age: timedelta,
    max_snapshot_age: timedelta,
    operator_halt: bool = False,
) -> SyntheticResumeReadiness:
    if order_journal.run_id != halt_journal.run_id or order_journal.path == halt_journal.path:
        return SyntheticResumeReadiness(False, ("recovery_journal_scope_mismatch",))
    try:
        cutoff = utc(sample.at)
    except ValueError:
        return SyntheticResumeReadiness(False, ("invalid_check_time",))
    if max_snapshot_age <= timedelta(0):
        raise ValueError("The synthetic snapshot age limit must be positive")
    status = exchange_status_for_readiness(
        exchange_receipts,
        feed=feed,
        symbol="SPY",
        session=cutoff.astimezone(EASTERN).date(),
        subscribed_at=subscribed_at,
        as_of=pd.Timestamp(cutoff),
    )
    exchange_blocker = None if status.state == "resumed" else status.state

    def journal_check(account_blockers=(), decision_cash=None):
        result = halt_journal.check(
            decision_id,
            sample,
            max_data_age=max_data_age,
            max_heartbeat_age=max_heartbeat_age,
            operator_halt=operator_halt,
            exchange_blocker=exchange_blocker,
            account_blockers=account_blockers,
        )
        return SyntheticResumeReadiness(
            result.allowed, result.reasons, decision_cash if result.allowed else None
        )

    try:
        with order_journal.hold_receipts():
            account = reconcile_recovered_order(
                order_journal, snapshot, as_of=cutoff, max_snapshot_age=max_snapshot_age
            )
            if not account.ready_for_new_decision:
                return journal_check(account.reasons)
            if (
                snapshot is not None
                and status.available_at is not None
                and snapshot.event_time < status.available_at
                and exchange_blocker is None
            ):
                return journal_check(("snapshot_precedes_exchange_resume",))
            return journal_check(decision_cash=account.decision_cash)
    except (OSError, sqlite3.Error):
        return journal_check(("order_journal_unavailable",))
