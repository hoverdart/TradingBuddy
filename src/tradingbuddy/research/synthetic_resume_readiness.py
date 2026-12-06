"""Combine exchange and account evidence before an offline restart decision."""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from hashlib import sha256
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
from tradingbuddy.research.synthetic_order_journal import (
    OrderJournalEvidence,
    SyntheticOrderJournal,
)
from tradingbuddy.research.synthetic_order_reconciliation import (
    SyntheticAccountSnapshot,
    reconcile_recovered_order,
)
from tradingbuddy.research.synthetic_session_control import (
    SyntheticCalendarEvidence,
    prepare_synthetic_session,
    verify_synthetic_session_sources,
)

SUBSCRIPTION_INTERRUPTED = "subscription_interrupted"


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

    kind: Literal["synthetic_resume_v1", "synthetic_entry_v1"]
    run_id: str
    feed: str
    subscribed_at_utc: str | None
    session_date_et: date
    exchange_receipts: tuple[RetainedExchangeStatus, ...]
    status_interruptions_at_utc: tuple[str | None, ...] = Field(
        default=(), exclude_if=lambda interruptions: not interruptions
    )
    snapshot: SyntheticAccountSnapshot | None
    max_snapshot_age: timedelta = Field(gt=timedelta(0))
    order_journal_sha256: str | None = None
    order_receipt_count: int | None = Field(
        default=None, ge=0, exclude_if=lambda count: count is None
    )
    order_conflict_seen: bool = Field(default=False, exclude_if=lambda seen: not seen)
    reconciled_cash_sha256: str | None = None
    calendar: SyntheticCalendarEvidence | None = Field(
        default=None, exclude_if=lambda evidence: evidence is None
    )

    @model_validator(mode="after")
    def require_entry_calendar(self) -> "SyntheticResumeEvidence":
        if (self.kind == "synthetic_entry_v1") != (self.calendar is not None):
            raise ValueError("Session-scoped readiness requires calendar evidence")
        if (
            self.order_receipt_count is not None or self.order_conflict_seen
        ) and self.order_journal_sha256 is None:
            raise ValueError("Retained order evidence requires an order journal digest")
        return self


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
    subscription = pd.Timestamp(evidence.subscribed_at_utc)
    interruptions = evidence.status_interruptions_at_utc
    if any(
        stamp is not None
        and (pd.isna(subscription) or subscription > cutoff or pd.Timestamp(stamp) >= subscription)
        for stamp in interruptions
    ):
        return TradingStatus(SUBSCRIPTION_INTERRUPTED)
    if None in interruptions:
        return TradingStatus("invalid_exchange_status_evidence")
    return exchange_status_for_readiness(
        (
            StatusReceipt(row.feed, pd.Timestamp(row.available_at_utc), row.message)
            for row in evidence.exchange_receipts
        ),
        feed=evidence.feed,
        symbol="SPY",
        session=evidence.session_date_et,
        subscribed_at=subscription,
        as_of=pd.Timestamp(cutoff),
    )


def _account_readiness(
    order_evidence: OrderJournalEvidence,
    evidence: SyntheticResumeEvidence,
    cutoff: datetime,
    status: TradingStatus,
) -> tuple[tuple[str, ...], CashAccount | None]:
    snapshot = evidence.snapshot
    account = reconcile_recovered_order(
        order_evidence, snapshot, as_of=cutoff, max_snapshot_age=evidence.max_snapshot_age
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
    attempt: ReadinessAudit,
    order_journal: SyntheticOrderJournal,
    *,
    halt_journal: HaltJournal | None = None,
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
        or any(
            stamp is not None and (_clock_text(stamp) != stamp or pd.Timestamp(stamp) > cutoff)
            for stamp in evidence.status_interruptions_at_utc
        )
    ):
        raise ValueError("Readiness source evidence scope disagrees")
    if evidence.calendar is not None:
        if halt_journal is None or halt_journal.run_id != evidence.run_id:
            return False
        if not verify_synthetic_session_sources(attempt, halt_journal, source=evidence.calendar):
            return False
    elif inputs.session_blocker is not None:
        raise ValueError("Unscoped restart evidence contains a session blocker")
    if evidence.order_journal_sha256 is None:
        return False
    orders = order_journal.evidence_at(
        cutoff,
        receipt_count=evidence.order_receipt_count,
        conflict_seen=evidence.order_conflict_seen,
    )
    if orders.sha256 != evidence.order_journal_sha256:
        raise ValueError("Readiness source evidence disagrees with the order journal")
    status = _exchange_status(evidence, cutoff)
    exchange_blocker = None if status.state == "resumed" else status.state
    blockers, cash = _account_readiness(orders, evidence, cutoff, status)
    if (
        exchange_blocker != inputs.exchange_blocker
        or (status.state == SUBSCRIPTION_INTERRUPTED and inputs.connected)
        or blockers != inputs.account_blockers
        or _cash_digest(cash) != evidence.reconciled_cash_sha256
    ):
        raise ValueError("Readiness source evidence does not reproduce the recorded check")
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
    session_date: date | None = None,
    status_interruptions: Iterable[datetime] = (),
) -> SyntheticResumeReadiness:
    """Check restart readiness using local interruption receipts for the selected status feed."""
    try:
        cutoff = utc(sample.at)
    except ValueError:
        return SyntheticResumeReadiness(False, ("invalid_check_time",))
    try:
        session = (
            prepare_synthetic_session(halt_journal, session_date, cutoff)
            if session_date is not None
            else None
        )
    except ValueError:
        return SyntheticResumeReadiness(False, ("invalid_session_check",))
    if session is not None and session.blocker == "scheduled_shutdown_unverified":
        return SyntheticResumeReadiness(False, (session.blocker,))
    if order_journal.run_id != halt_journal.run_id or order_journal.path == halt_journal.path:
        return SyntheticResumeReadiness(False, ("recovery_journal_scope_mismatch",))
    if max_snapshot_age <= timedelta(0):
        raise ValueError("The synthetic snapshot age limit must be positive")
    subscription = _clock_text(subscribed_at)
    evidence = SyntheticResumeEvidence(
        kind="synthetic_entry_v1" if session is not None else "synthetic_resume_v1",
        run_id=halt_journal.run_id,
        feed=feed,
        subscribed_at_utc=subscription,
        session_date_et=cutoff.astimezone(EASTERN).date(),
        exchange_receipts=_visible_exchange_receipts(exchange_receipts, subscription, cutoff),
        status_interruptions_at_utc=tuple(
            stamp
            for observed_at in status_interruptions
            if (stamp := _clock_text(observed_at)) is None or pd.Timestamp(stamp) <= cutoff
        ),
        snapshot=snapshot if snapshot is not None and snapshot.available_at <= cutoff else None,
        max_snapshot_age=max_snapshot_age,
        calendar=session.evidence if session is not None else None,
    )
    status = _exchange_status(evidence, cutoff)
    exchange_blocker = None if status.state == "resumed" else status.state
    effective_sample = (
        replace(sample, connected=False) if status.state == SUBSCRIPTION_INTERRUPTED else sample
    )

    def journal_check(source, account_blockers, decision_cash=None):
        result = halt_journal.check(
            decision_id,
            effective_sample,
            max_data_age=max_data_age,
            max_heartbeat_age=max_heartbeat_age,
            operator_halt=operator_halt,
            session_blocker=session.blocker if session is not None else None,
            exchange_blocker=exchange_blocker,
            account_blockers=account_blockers,
            source_evidence=source.model_dump(mode="json"),
        )
        return SyntheticResumeReadiness(
            result.allowed, result.reasons, decision_cash if result.allowed else None
        )

    try:
        with order_journal.hold_receipts():
            orders = order_journal.evidence_at(cutoff)
            blockers, cash = _account_readiness(orders, evidence, cutoff, status)
            retained = evidence.model_copy(
                update={
                    "order_journal_sha256": orders.sha256,
                    "order_receipt_count": len(orders.receipts),
                    "order_conflict_seen": orders.conflict is not None,
                    "reconciled_cash_sha256": _cash_digest(cash),
                }
            )
            return journal_check(retained, blockers, cash)
    except (OSError, ValueError, sqlite3.Error):
        return journal_check(evidence, ("order_journal_unavailable",))
