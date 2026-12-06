"""Confirm synthetic shutdown state after a durable stop on new entries."""

import hashlib
import json
import os
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from buddycore.contracts import utc
from buddycore.halt import HaltJournal
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish
from tradingbuddy.research.synthetic_order_journal import (
    SubsequentOrderEvidence,
    SyntheticOrderJournal,
)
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
    state: Literal[
        "shutdown_unverified", "account_unverified", "exposure_unresolved", "confirmed_flat"
    ]
    reasons: tuple[str, ...] = ()
    held_shares: int | None = None
    open_order_count: int | None = None


MICROSECOND = timedelta(microseconds=1)
RECONCILED_STATES = {"exposure_unresolved", "confirmed_flat"}


class ShutdownAccountEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    shutdown_receipt_sha256: str
    order_journal_sha256: str
    snapshot_age_limit_microseconds: int = Field(strict=True, gt=0, le=timedelta.max // MICROSECOND)
    snapshot: SyntheticAccountSnapshot
    evidence_sha256: str


def _payload_sha256(payload: dict) -> str:
    raw = json.dumps(payload, default=str, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _receipt_prefix(run_id: str, shutdown_id: str) -> str:
    scope = json.dumps([run_id, shutdown_id], ensure_ascii=True).encode()
    return f"shutdown-{hashlib.sha256(scope).hexdigest()}-"


def _receipt_name(run_id: str, shutdown_id: str, checked_at: datetime) -> str:
    timestamp = utc(checked_at).isoformat(timespec="microseconds").replace(":", "")
    return f"{_receipt_prefix(run_id, shutdown_id)}{timestamp}.json"


def _evidence_path(path: Path, kind: Literal["order", "account"]) -> Path:
    companion = path.with_name(f"{kind}-evidence-{path.name}")
    if _check(companion, collection=True) != companion or companion.is_symlink():
        raise ValueError(f"Unexpected shutdown {kind} evidence path")
    return companion


def _retain_receipt(path: Path, payload: dict, *, sync_directory: bool) -> None:
    try:
        if sync_directory:
            path.parent.mkdir(mode=0o700, exist_ok=True)
        publish(path, payload)
        if sync_directory:
            for directory in (path.parent, path.parent.parent):
                descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
    except OSError as error:
        raise ValueError("Could not retain the synthetic shutdown receipt") from error


def _reconciled_outcome(check, snapshot):
    reasons = check.reasons
    if snapshot.held_shares:
        reasons += ("position_still_held",)
    return "exposure_unresolved" if reasons else "confirmed_flat", reasons


def latest_synthetic_shutdown_check(
    halt_journal: HaltJournal, shutdown_id: str, receipt_directory: Path
) -> SyntheticShutdownCheck | None:
    """Read the latest archived check for the operator, ordered by its fixture cutoff."""
    root = _check(receipt_directory, collection=True)
    prefix = _receipt_prefix(halt_journal.run_id, shutdown_id)
    # iterdir surfaces inaccessible directories instead of treating them as empty.
    try:
        paths = [path for path in root.iterdir() if path.match(f"{prefix}*.json")]
    except FileNotFoundError:
        return None
    if not paths:
        return None
    path = max(paths)
    if _check(path, collection=True) != path or path.is_symlink() or not path.is_file():
        raise ValueError("Unexpected shutdown receipt path")
    report = TypeAdapter(SyntheticShutdownCheck).validate_json(path.read_bytes(), strict=True)
    if (
        report.run_id != halt_journal.run_id
        or report.shutdown_id != shutdown_id
        or path.name != _receipt_name(report.run_id, report.shutdown_id, report.checked_at)
    ):
        raise ValueError("Shutdown receipt identity disagrees")
    if report.state in RECONCILED_STATES:
        _check(halt_journal.path, collection=True)
        halt = halt_journal.shutdown_evidence(shutdown_id)
        if (
            halt is None
            or report.halted_at != halt[0]
            or halt[0] >= report.checked_at
            or "clock_regressed" in halt[1]
        ):
            raise ValueError("Account receipt disagrees with shutdown evidence")
        if report.state == "confirmed_flat" and (
            report.reasons or report.held_shares != 0 or report.open_order_count != 0
        ):
            raise ValueError("Flat-account receipt reports unresolved exposure")
    elif report.held_shares is not None or report.open_order_count is not None:
        raise ValueError("Unverified shutdown receipt reports account quantities")
    return report


def verify_shutdown_order_evidence(
    report: SyntheticShutdownCheck, order_journal: SyntheticOrderJournal, receipt_directory: Path
) -> SubsequentOrderEvidence:
    """Reconstruct a retained account check and identify evidence outside its snapshot."""
    if report.state not in RECONCILED_STATES or order_journal.run_id != report.run_id:
        raise ValueError("Shutdown order evidence scope disagrees")
    root = _check(receipt_directory, collection=True)
    receipt = root / _receipt_name(report.run_id, report.shutdown_id, report.checked_at)
    order_path = _evidence_path(receipt, "order")
    if not order_path.is_file():
        raise ValueError("Shutdown order evidence was not retained")
    # A matching account could only be retained before a conflicting receipt was known.
    orders = order_journal.evidence_at(report.checked_at, conflict_seen=False)
    order_digest = orders.sha256
    if json.loads(order_path.read_bytes()) != {"order_journal_sha256": order_digest}:
        raise ValueError("Shutdown order evidence disagrees with the journal")

    account_path = _evidence_path(receipt, "account")
    if not account_path.is_file():
        raise ValueError("Shutdown account snapshot and age limit were not retained")
    evidence = ShutdownAccountEvidence.model_validate_json(account_path.read_bytes(), strict=True)
    inputs = evidence.model_dump(mode="json", exclude={"evidence_sha256"})
    if (
        evidence.evidence_sha256 != _payload_sha256(inputs)
        or evidence.shutdown_receipt_sha256 != _payload_sha256(asdict(report))
        or evidence.order_journal_sha256 != order_digest
    ):
        raise ValueError("Shutdown account evidence does not match the retained check")
    snapshot = evidence.snapshot
    if report.halted_at is None or snapshot.event_time <= report.halted_at:
        raise ValueError("Shutdown account snapshot precedes the recorded halt")
    check = reconcile_recovered_order(
        orders,
        snapshot,
        as_of=report.checked_at,
        max_snapshot_age=timedelta(microseconds=evidence.snapshot_age_limit_microseconds),
    )
    state, reasons = _reconciled_outcome(check, snapshot)
    if not check.reconciled or (
        report.state,
        report.reasons,
        report.held_shares,
        report.open_order_count,
    ) != (state, reasons, snapshot.held_shares, len(snapshot.open_orders)):
        raise ValueError("Shutdown account evidence does not reproduce the retained account state")
    return order_journal.subsequent_evidence(orders)


def check_synthetic_shutdown(
    halt_journal: HaltJournal,
    order_journal: SyntheticOrderJournal,
    shutdown_id: str,
    snapshot: SyntheticAccountSnapshot | None,
    *,
    as_of: datetime,
    max_snapshot_age: timedelta,
    receipt_path: Path | None = None,
    receipt_directory: Path | None = None,
) -> SyntheticShutdownCheck:
    """Read committed shutdown and snapshot evidence at a shared cutoff."""
    cutoff = utc(as_of)
    halt_path = _check(halt_journal.path, collection=True)
    if max_snapshot_age <= timedelta(0):
        raise ValueError("The synthetic snapshot age limit must be positive")
    receipt = None
    if receipt_directory is not None:
        if receipt_path is not None:
            raise ValueError("Choose one shutdown receipt destination")
        root = _check(receipt_directory, collection=True)
        receipt_path = root / _receipt_name(halt_journal.run_id, shutdown_id, cutoff)
    if receipt_path is not None:
        receipt = _check(receipt_path, collection=True)
        if receipt_directory is not None and (receipt != receipt_path or receipt_path.is_symlink()):
            raise ValueError("Unexpected shutdown receipt path")
        if receipt in (order_journal.path, halt_path):
            raise ValueError("Shutdown receipt requires a separate evidence path")

    def result(
        state, reasons=(), *, halted_at=None, account: SyntheticAccountSnapshot | None = None
    ):
        report = SyntheticShutdownCheck(
            halt_journal.run_id,
            shutdown_id,
            cutoff,
            halted_at,
            state,
            reasons,
            account.held_shares if account is not None else None,
            len(account.open_orders) if account is not None else None,
        )
        if receipt is not None:
            if account is not None and receipt_directory is not None:
                order_digest = order_journal.evidence_digest(cutoff)
                _retain_receipt(
                    _evidence_path(receipt, "order"),
                    {"order_journal_sha256": order_digest},
                    sync_directory=True,
                )
                inputs = {
                    "shutdown_receipt_sha256": _payload_sha256(asdict(report)),
                    "order_journal_sha256": order_digest,
                    "snapshot_age_limit_microseconds": max_snapshot_age // MICROSECOND,
                    "snapshot": account.model_dump(mode="json"),
                }
                _retain_receipt(
                    _evidence_path(receipt, "account"),
                    {**inputs, "evidence_sha256": _payload_sha256(inputs)},
                    sync_directory=True,
                )
            _retain_receipt(receipt, asdict(report), sync_directory=receipt_directory is not None)
        return report

    if order_journal.run_id != halt_journal.run_id or order_journal.path == halt_path:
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
            state, reasons = _reconciled_outcome(check, snapshot)
            return result(state, reasons, halted_at=halted_at, account=snapshot)
    except (OSError, sqlite3.Error):
        return result("account_unverified", ("order_journal_unavailable",), halted_at=halted_at)
