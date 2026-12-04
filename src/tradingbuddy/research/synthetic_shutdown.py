"""Confirm synthetic shutdown state after a durable stop on new entries."""

import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from buddycore.contracts import utc
from buddycore.halt import HaltJournal
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_order_reconciliation import (
    SyntheticAccountSnapshot,
    reconcile_recovered_order,
)


@dataclass(frozen=True)
class SyntheticShutdownCheck:
    run_id: str
    shutdown_id: str
    checked_at: datetime
    halted_at: datetime | None
    state: str
    reasons: tuple[str, ...] = ()
    held_shares: int | None = None
    open_order_count: int | None = None


def check_synthetic_shutdown(
    halt_journal: HaltJournal,
    order_journal: SyntheticOrderJournal,
    shutdown_id: str,
    snapshot: SyntheticAccountSnapshot | None,
    *,
    as_of: datetime,
    max_snapshot_age: timedelta,
    receipt_path: Path | None = None,
) -> SyntheticShutdownCheck:
    """Read committed shutdown and snapshot evidence at a shared cutoff."""
    cutoff = utc(as_of)
    if max_snapshot_age <= timedelta(0):
        raise ValueError("The synthetic snapshot age limit must be positive")
    receipt = None
    if receipt_path is not None:
        receipt = _check(receipt_path, collection=True)
        if receipt == order_journal.path or receipt == halt_journal.path.resolve():
            raise ValueError("Shutdown receipt requires a separate evidence path")

    def result(state, reasons=(), *, halted_at=None, held_shares=None, open_order_count=None):
        report = SyntheticShutdownCheck(
            halt_journal.run_id,
            shutdown_id,
            cutoff,
            halted_at,
            state,
            reasons,
            held_shares,
            open_order_count,
        )
        if receipt is not None:
            try:
                publish(receipt, asdict(report))
            except OSError as error:
                raise ValueError("Could not retain the synthetic shutdown receipt") from error
        return report

    if (
        order_journal.run_id != halt_journal.run_id
        or order_journal.path == halt_journal.path.resolve()
    ):
        return result("shutdown_unverified", ("shutdown_journal_scope_mismatch",))
    try:
        recorded = halt_journal.shutdown_evidence(shutdown_id)
    except (OSError, ValueError, sqlite3.Error):
        return result("shutdown_unverified", ("shutdown_journal_unavailable",))
    if recorded is None or recorded[0] > cutoff:
        return result("shutdown_unverified", ("shutdown_not_visible",))
    halted_at, halt_reasons = recorded
    if "clock_regressed" in halt_reasons:
        return result("account_unverified", ("shutdown_clock_regressed",), halted_at=halted_at)
    if (
        snapshot is not None
        and snapshot.available_at <= cutoff
        and snapshot.event_time <= halted_at
    ):
        return result("account_unverified", ("snapshot_precedes_shutdown",), halted_at=halted_at)

    try:
        with order_journal.hold_receipts():
            check = reconcile_recovered_order(
                order_journal, snapshot, as_of=cutoff, max_snapshot_age=max_snapshot_age
            )
            if not check.reconciled or snapshot is None:
                return result("account_unverified", check.reasons, halted_at=halted_at)
            reasons = check.reasons
            if snapshot.held_shares:
                reasons += ("position_still_held",)
            return result(
                "exposure_unresolved" if reasons else "confirmed_flat",
                reasons,
                halted_at=halted_at,
                held_shares=snapshot.held_shares,
                open_order_count=len(snapshot.open_orders),
            )
    except (OSError, sqlite3.Error):
        return result("account_unverified", ("order_journal_unavailable",), halted_at=halted_at)
