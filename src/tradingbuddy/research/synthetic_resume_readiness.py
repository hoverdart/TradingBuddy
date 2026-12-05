"""Combine exchange and account evidence before an offline restart decision."""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from buddycore.accounting import CashAccount
from buddycore.contracts import utc
from buddycore.halt import HaltJournal, HealthSample, ReadinessAudit
from tradingbuddy.research.alpaca_status_projection import (
    StatusReceipt,
    TradingStatus,
    exchange_status_for_readiness,
)
from tradingbuddy.research.alpaca_trade_window import utc_timestamp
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


class RetainedExchangeStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    feed: str
    available_at_utc: str | None
    message: dict[str, str | None]


class SyntheticResumeEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["synthetic_resume_v1"]
    run_id: str
    feed: str
    subscribed_at_utc: str | None
    session_date_et: date
    exchange_receipts: tuple[RetainedExchangeStatus, ...]
    snapshot: SyntheticAccountSnapshot | None
    max_snapshot_age: timedelta = Field(gt=timedelta(0))
    order_journal_sha256: str | None = None
    reconciled_cash_sha256: str | None = None


def _clock_text(value) -> str | None:
    try:
        return utc_timestamp(value).isoformat()
    except (OverflowError, TypeError, ValueError):
        return None


def _visible_exchange_receipts(receipts, subscribed_at, cutoff):
    if subscribed_at is None:
        return ()
    subscription = pd.Timestamp(subscribed_at)
    if subscription > cutoff:
        return ()
    visible = []
    for receipt in receipts:
        available_at = _clock_text(receipt.available_at)
        if available_at is None:
            visible.append(
                RetainedExchangeStatus(feed=receipt.feed, available_at_utc=None, message={})
            )
            continue
        if not subscription <= pd.Timestamp(available_at) <= cutoff:
            continue
        raw = receipt.message if isinstance(receipt.message, Mapping) else {}
        message = {
            key: value if isinstance(value, str) else None
            for key, value in raw.items()
            if key in {"S", "T", "sc", "z"}
        }
        if "t" in raw:
            message["t"] = _clock_text(raw["t"])
        visible.append(
            RetainedExchangeStatus(
                feed=receipt.feed, available_at_utc=available_at, message=message
            )
        )
    return tuple(visible)


def _exchange_status(evidence: SyntheticResumeEvidence, cutoff: datetime) -> TradingStatus:
    return exchange_status_for_readiness(
        (
            StatusReceipt(row.feed, pd.Timestamp(row.available_at_utc), row.message)
            for row in evidence.exchange_receipts
        ),
        feed=evidence.feed,
        symbol="SPY",
        session=evidence.session_date_et,
        subscribed_at=pd.Timestamp(evidence.subscribed_at_utc),
        as_of=pd.Timestamp(cutoff),
    )


def _account_readiness(
    order_journal: SyntheticOrderJournal,
    evidence: SyntheticResumeEvidence,
    cutoff: datetime,
    status: TradingStatus,
) -> tuple[tuple[str, ...], CashAccount | None]:
    snapshot = evidence.snapshot
    account = reconcile_recovered_order(
        order_journal, snapshot, as_of=cutoff, max_snapshot_age=evidence.max_snapshot_age
    )
    if not account.ready_for_new_decision:
        return account.reasons, None
    if (
        snapshot is not None
        and status.state == "resumed"
        and status.available_at is not None
        and snapshot.event_time < status.available_at
    ):
        return ("snapshot_precedes_exchange_resume",), None
    return (), account.decision_cash


def _cash_digest(cash: CashAccount | None) -> str | None:
    if cash is None:
        return None
    payload = json.dumps(cash.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def verify_synthetic_resume_sources(
    attempt: ReadinessAudit, order_journal: SyntheticOrderJournal
) -> bool:
    """Rebuild the upstream blockers and candidate cash at the recorded cutoff."""
    inputs = attempt.inputs
    if inputs is None or inputs.source_evidence is None:
        return False
    evidence = SyntheticResumeEvidence.model_validate_json(
        json.dumps(inputs.source_evidence), strict=True
    )
    cutoff = utc(pd.Timestamp(attempt.checked_at_utc))
    if (
        evidence.run_id != order_journal.run_id
        or evidence.session_date_et != cutoff.astimezone(EASTERN).date()
        or (evidence.snapshot is not None and evidence.snapshot.available_at > cutoff)
        or any(
            row.available_at_utc is not None and pd.Timestamp(row.available_at_utc) > cutoff
            for row in evidence.exchange_receipts
        )
    ):
        raise ValueError("Readiness source evidence scope disagrees")
    if evidence.order_journal_sha256 is None:
        return False
    if order_journal.evidence_digest(cutoff) != evidence.order_journal_sha256:
        raise ValueError("Readiness source evidence disagrees with the order journal")
    status = _exchange_status(evidence, cutoff)
    exchange_blocker = None if status.state == "resumed" else status.state
    blockers, cash = _account_readiness(order_journal, evidence, cutoff, status)
    if (
        exchange_blocker != inputs.exchange_blocker
        or blockers != inputs.account_blockers
        or _cash_digest(cash) != evidence.reconciled_cash_sha256
    ):
        raise ValueError("Readiness source evidence does not reproduce the recorded check")
    if order_journal.evidence_digest(cutoff) != evidence.order_journal_sha256:
        raise ValueError("Order journal evidence changed during readiness verification")
    return True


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
    subscription = _clock_text(subscribed_at)
    evidence = SyntheticResumeEvidence(
        kind="synthetic_resume_v1",
        run_id=halt_journal.run_id,
        feed=feed,
        subscribed_at_utc=subscription,
        session_date_et=cutoff.astimezone(EASTERN).date(),
        exchange_receipts=_visible_exchange_receipts(exchange_receipts, subscription, cutoff),
        snapshot=snapshot if snapshot is not None and snapshot.available_at <= cutoff else None,
        max_snapshot_age=max_snapshot_age,
    )
    status = _exchange_status(evidence, cutoff)
    exchange_blocker = None if status.state == "resumed" else status.state

    def journal_check(source, account_blockers, decision_cash=None):
        result = halt_journal.check(
            decision_id,
            sample,
            max_data_age=max_data_age,
            max_heartbeat_age=max_heartbeat_age,
            operator_halt=operator_halt,
            exchange_blocker=exchange_blocker,
            account_blockers=account_blockers,
            source_evidence=source.model_dump(mode="json"),
        )
        return SyntheticResumeReadiness(
            result.allowed, result.reasons, decision_cash if result.allowed else None
        )

    try:
        with order_journal.hold_receipts():
            order_digest = order_journal.evidence_digest(cutoff)
            blockers, cash = _account_readiness(order_journal, evidence, cutoff, status)
            retained = evidence.model_copy(
                update={
                    "order_journal_sha256": order_digest,
                    "reconciled_cash_sha256": _cash_digest(cash),
                }
            )
            return journal_check(retained, blockers, cash)
    except (OSError, ValueError, sqlite3.Error):
        return journal_check(evidence, ("order_journal_unavailable",))
