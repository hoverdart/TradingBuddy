"""Durable entry-readiness checks for an offline operational rehearsal."""

import json
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from buddycore.contracts import utc
from buddycore.sqlite_recovery import committed_snapshot


@dataclass(frozen=True)
class HealthSample:
    at: datetime
    connected: bool
    data_event_at: datetime | None
    data_available_at: datetime | None
    heartbeat_at: datetime | None


@dataclass(frozen=True)
class Readiness:
    allowed: bool
    reasons: tuple[str, ...]


def health_failures(
    sample: HealthSample, *, max_data_age: timedelta, max_heartbeat_age: timedelta
) -> tuple[str, ...]:
    if min(max_data_age, max_heartbeat_age) <= timedelta(0):
        raise ValueError("Health age limits must be positive")
    now = utc(sample.at)
    failed = []
    if not sample.connected:
        failed.append("disconnected")
    if sample.data_event_at is None or sample.data_available_at is None:
        failed.append("missing_data")
    else:
        event, available = utc(sample.data_event_at), utc(sample.data_available_at)
        if event > now or available > now:
            failed.append("future_data")
        elif available < event:
            failed.append("available_before_event")
        elif now - event > max_data_age:
            failed.append("stale_data")
    if sample.heartbeat_at is None:
        failed.append("missing_heartbeat")
    else:
        age = now - utc(sample.heartbeat_at)
        if age < timedelta(0):
            failed.append("future_heartbeat")
        elif age > max_heartbeat_age:
            failed.append("stale_heartbeat")
    return tuple(failed)


class HaltJournal:
    """A halt is permanent for this journal. Entry readiness never opens an order."""

    def __init__(self, path: Path, run_id: str) -> None:
        if not run_id.strip():
            raise ValueError("Run identifier is required")
        self.path = path.absolute()
        self.run_id = run_id

    @classmethod
    def initialize(cls, path: Path, run_id: str) -> "HaltJournal":
        journal = cls(path, run_id)
        # Create explicitly. Reopening a missing or broken journal never initializes it.
        fd = os.open(journal.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(journal._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE identity (singleton INTEGER PRIMARY KEY CHECK(singleton = 1), "
                "run_id TEXT NOT NULL)"
            )
            connection.execute(
                """
                CREATE TABLE checks (
                    sequence INTEGER PRIMARY KEY,
                    decision_id TEXT NOT NULL,
                    checked_at TEXT NOT NULL,
                    outcome TEXT NOT NULL CHECK (outcome IN ('ready', 'blocked', 'halted')),
                    reasons TEXT NOT NULL
                )
                """
            )
            connection.execute("CREATE INDEX checks_by_decision ON checks (decision_id)")
            connection.execute(
                "CREATE INDEX halt_events ON checks (outcome) WHERE outcome = 'halted'"
            )
            connection.execute("INSERT INTO identity VALUES (1, ?)", (run_id,))
        return journal

    def _connect(self, mode: str = "rw") -> sqlite3.Connection:
        timeout = 1 if mode == "rw" else 5
        connection = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True, timeout=timeout)
        try:
            if mode == "rw":
                connection.execute("PRAGMA synchronous=FULL")
        except sqlite3.Error:
            connection.close()
            raise
        return connection

    def _require_identity(self, connection: sqlite3.Connection) -> None:
        identity = connection.execute("SELECT run_id FROM identity WHERE singleton = 1").fetchone()
        if identity != (self.run_id,):
            raise ValueError("Journal run identity disagrees")

    def _shutdown_record(self, connection, shutdown_id):
        rows = connection.execute(
            "SELECT checked_at, outcome, reasons FROM checks WHERE decision_id = ?",
            (f"shutdown:{shutdown_id}",),
        ).fetchall()
        if not rows:
            return None
        if (
            len(rows) != 1
            or rows[0][1] != "halted"
            or "session_shutdown" not in json.loads(rows[0][2])
        ):
            raise ValueError("Conflicting shutdown identifier")
        return utc(datetime.fromisoformat(rows[0][0])), tuple(json.loads(rows[0][2]))

    def record_shutdown(self, shutdown_id: str, *, at: datetime) -> datetime:
        """Latch the run before inspecting any order or account evidence."""
        now = utc(at)
        if not shutdown_id.strip():
            raise ValueError("Shutdown identifier is required")
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_identity(connection)
            existing = self._shutdown_record(connection, shutdown_id)
            if existing is not None:
                return existing[0]
            last = connection.execute(
                "SELECT checked_at FROM checks ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            reasons = ["session_shutdown"]
            if last and now < utc(datetime.fromisoformat(last[0])):
                reasons.append("clock_regressed")
            connection.execute(
                "INSERT INTO checks (decision_id, checked_at, outcome, reasons) "
                "VALUES (?, ?, ?, ?)",
                (f"shutdown:{shutdown_id}", now.isoformat(), "halted", json.dumps(reasons)),
            )
        return now

    def shutdown_evidence(self, shutdown_id: str) -> tuple[datetime, tuple[str, ...]] | None:
        """Retrieve the committed shutdown event for this run and identifier."""
        if not shutdown_id.strip():
            raise ValueError("Shutdown identifier is required")
        with committed_snapshot(self._connect) as connection:
            self._require_identity(connection)
            return self._shutdown_record(connection, shutdown_id)

    def check(
        self,
        decision_id: str,
        sample: HealthSample,
        *,
        max_data_age: timedelta,
        max_heartbeat_age: timedelta,
        operator_halt: bool = False,
        session_blocker: str | None = None,
        exchange_blocker: str | None = None,
        account_blockers: tuple[str, ...] = (),
    ) -> Readiness:
        if not decision_id.strip():
            raise ValueError("Decision identifier is required")
        if decision_id.startswith("shutdown:"):
            raise ValueError("Use record_shutdown for shutdown identifiers")
        try:
            now = utc(sample.at)
        except ValueError:
            return Readiness(False, ("invalid_check_time",))
        try:
            failures = health_failures(
                sample, max_data_age=max_data_age, max_heartbeat_age=max_heartbeat_age
            )
        except ValueError:
            failures = ("invalid_health_evidence",)
        if operator_halt:
            failures += ("operator_halt",)
        try:
            with closing(self._connect()) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                identity = connection.execute(
                    "SELECT run_id FROM identity WHERE singleton = 1"
                ).fetchone()
                if identity != (self.run_id,):
                    return Readiness(False, ("journal_run_mismatch",))
                last = connection.execute(
                    "SELECT checked_at FROM checks ORDER BY sequence DESC LIMIT 1"
                ).fetchone()
                if last and now < utc(datetime.fromisoformat(last[0])):
                    failures += ("clock_regressed",)
                prior_halt = connection.execute(
                    "SELECT 1 FROM checks WHERE outcome = 'halted' LIMIT 1"
                ).fetchone()
                duplicate = connection.execute(
                    "SELECT 1 FROM checks WHERE decision_id = ? LIMIT 1", (decision_id,)
                ).fetchone()
                if prior_halt:
                    outcome, reasons = "blocked", ("halt_latched", *failures)
                elif failures:
                    outcome, reasons = "halted", failures
                elif duplicate:
                    outcome, reasons = "blocked", ("duplicate_decision",)
                elif (
                    session_blocker is not None or exchange_blocker is not None or account_blockers
                ):
                    clock_and_exchange = tuple(
                        reason
                        for reason in (session_blocker, exchange_blocker)
                        if reason is not None
                    )
                    outcome, reasons = "blocked", (*clock_and_exchange, *account_blockers)
                else:
                    outcome, reasons = "ready", ()
                connection.execute(
                    "INSERT INTO checks (decision_id, checked_at, outcome, reasons) "
                    "VALUES (?, ?, ?, ?)",
                    (decision_id, now.isoformat(), outcome, json.dumps(reasons)),
                )
            return Readiness(outcome == "ready", reasons)
        except (sqlite3.Error, ValueError):
            return Readiness(False, ("journal_unavailable",))
