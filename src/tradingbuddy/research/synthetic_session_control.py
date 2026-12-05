"""Apply the exchange session clock to a durable offline halt rehearsal."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from importlib.metadata import version
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict

from buddycore.contracts import utc
from buddycore.halt import HaltJournal, HealthSample, Readiness, ReadinessAudit
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.strategies.replay import EASTERN, TIMED_FLATTEN_LEAD, entry_minute

CALENDAR_VERSION = version("exchange-calendars")
SessionSourceKind = Literal["synthetic_session_v1", "synthetic_scheduled_shutdown_v1"]


@dataclass(frozen=True)
class SyntheticSessionClock:
    session_date: date
    opening: datetime
    closing: datetime

    @classmethod
    def for_date(cls, session_date: date) -> "SyntheticSessionClock | None":
        day = session_date.isoformat()
        sessions = schedule(day, day)
        if sessions.empty:
            return None
        session = sessions.iloc[0]
        return cls(
            session_date, utc(session.open.to_pydatetime()), utc(session.close.to_pydatetime())
        )

    @property
    def shutdown_id(self) -> str:
        return f"scheduled-{self.session_date.isoformat()}"

    @property
    def shutdown_due_at(self) -> datetime:
        return self.closing - TIMED_FLATTEN_LEAD

    def entry_blocker(self, at: datetime) -> str | None:
        now = utc(at)
        if not self.opening <= now < self.closing:
            return "outside_exchange_session"
        if self.closing.astimezone(EASTERN).time() < time(16):
            return "early_close_entry_skip"
        if not entry_minute(self.opening, self.closing, now):
            return "outside_entry_minute"
        return None

    def latch_if_due(self, journal: HaltJournal, *, at: datetime) -> datetime | None:
        """Run the scheduled safety latch even when there is no entry candidate."""
        now = utc(at)
        if now < self.shutdown_due_at:
            return None
        _check(journal.path, collection=True)
        source = _calendar_evidence("synthetic_scheduled_shutdown_v1", self.session_date, self)
        return journal.record_shutdown(
            self.shutdown_id, at=now, source_evidence=source.model_dump(mode="json")
        )


class SyntheticCalendarEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: SessionSourceKind
    calendar: Literal["XNYS"]
    calendar_version: str
    session_date_et: date
    lookup_available: bool
    clock: SyntheticSessionClock | None
    shutdown_due_at_utc: str | None
    halted_at_utc: str | None


def _calendar_evidence(kind, session_date, clock, *, lookup_available=True, halted_at=None):
    return SyntheticCalendarEvidence(
        kind=kind,
        calendar="XNYS",
        calendar_version=CALENDAR_VERSION,
        session_date_et=session_date,
        lookup_available=lookup_available,
        clock=clock,
        shutdown_due_at_utc=clock.shutdown_due_at.isoformat() if clock is not None else None,
        halted_at_utc=halted_at.isoformat() if halted_at is not None else None,
    )


def verify_synthetic_session_sources(
    attempt: ReadinessAudit,
    journal: HaltJournal,
    *,
    source: SyntheticCalendarEvidence | None = None,
) -> bool:
    """Rebuild the session gate and any preceding timer latch from saved calendar inputs."""
    if source is None:
        raw = attempt.source_evidence
        if raw is None:
            return False
        source = SyntheticCalendarEvidence.model_validate_json(json.dumps(raw), strict=True)
    if not source.lookup_available or source.calendar_version != CALENDAR_VERSION:
        return False
    clock = SyntheticSessionClock.for_date(source.session_date_et)
    due = clock.shutdown_due_at if clock is not None else None
    if source.clock != clock or source.shutdown_due_at_utc != (due.isoformat() if due else None):
        raise ValueError("Session evidence disagrees with the XNYS calendar or shutdown deadline")
    checked_at = utc(pd.Timestamp(attempt.checked_at_utc))
    if source.kind == "synthetic_scheduled_shutdown_v1":
        if (
            attempt.inputs is not None
            or clock is None
            or checked_at < clock.shutdown_due_at
            or attempt.decision_id != f"shutdown:{clock.shutdown_id}"
            or source.halted_at_utc is not None
        ):
            raise ValueError("Scheduled shutdown did not reproduce at the recorded clock")
        return True

    blocker = clock.entry_blocker(checked_at) if clock is not None else "no_exchange_session"
    if attempt.inputs is None or blocker != attempt.inputs.session_blocker:
        raise ValueError("Session evidence does not reproduce the recorded entry blocker")
    if clock is None or checked_at < clock.shutdown_due_at:
        if source.halted_at_utc is not None:
            raise ValueError("Session evidence claims a shutdown before its deadline")
        return True
    shutdowns = journal.audit(f"shutdown:{clock.shutdown_id}")
    if len(shutdowns) != 1:
        raise ValueError("Session evidence does not match a preceding scheduled shutdown")
    (shutdown,) = shutdowns
    if shutdown.sequence >= attempt.sequence or shutdown.checked_at_utc != source.halted_at_utc:
        raise ValueError("Session evidence does not match a preceding scheduled shutdown")
    return verify_synthetic_session_sources(shutdown, journal)


@dataclass(frozen=True)
class SyntheticSessionReadiness:
    clock: SyntheticSessionClock | None
    halted_at: datetime | None
    readiness: Readiness


@dataclass(frozen=True)
class PreparedSyntheticSession:
    evidence: SyntheticCalendarEvidence
    halted_at: datetime | None
    blocker: str | None


def prepare_synthetic_session(
    journal: HaltJournal, session_date: date, cutoff: datetime
) -> PreparedSyntheticSession:
    """Resolve the session rules and commit any due latch before checking an entry."""
    _check(journal.path, collection=True)
    now = utc(cutoff)
    lookup_available = True
    try:
        clock = SyntheticSessionClock.for_date(session_date)
        blocker = clock.entry_blocker(now) if clock else "no_exchange_session"
    except (OSError, ValueError):
        clock = None
        lookup_available = False
        blocker = "session_calendar_unavailable"
    try:
        halted_at = clock.latch_if_due(journal, at=now) if clock else None
    except (OSError, ValueError, sqlite3.Error):
        halted_at = None
        blocker = "scheduled_shutdown_unverified"
    source = _calendar_evidence(
        "synthetic_session_v1",
        session_date,
        clock,
        lookup_available=lookup_available,
        halted_at=halted_at,
    )
    return PreparedSyntheticSession(source, halted_at, blocker)


def check_synthetic_session(
    journal: HaltJournal,
    session_date: date,
    decision_id: str,
    sample: HealthSample,
    *,
    max_data_age: timedelta,
    max_heartbeat_age: timedelta,
) -> SyntheticSessionReadiness:
    """Check entries on the run's session clock and commit a due shutdown first."""
    try:
        session = prepare_synthetic_session(journal, session_date, sample.at)
    except ValueError:
        return SyntheticSessionReadiness(None, None, Readiness(False, ("invalid_session_check",)))
    if session.blocker == "scheduled_shutdown_unverified":
        return SyntheticSessionReadiness(
            session.evidence.clock, None, Readiness(False, (session.blocker,))
        )
    readiness = journal.check(
        decision_id,
        sample,
        max_data_age=max_data_age,
        max_heartbeat_age=max_heartbeat_age,
        session_blocker=session.blocker,
        source_evidence=session.evidence.model_dump(mode="json"),
    )
    return SyntheticSessionReadiness(session.evidence.clock, session.halted_at, readiness)
