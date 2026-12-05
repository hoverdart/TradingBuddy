"""Durable entry-readiness checks for an offline operational rehearsal."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter

from buddycore.contracts import utc
from buddycore.sqlite_recovery import committed_snapshot, stage_new_journal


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


class ReadinessInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1]
    checked_at_utc: str
    connected: bool
    data_event_at: str | None
    data_available_at: str | None
    heartbeat_at: str | None
    max_data_age: timedelta
    max_heartbeat_age: timedelta
    operator_halt: bool
    session_blocker: str | None
    exchange_blocker: str | None
    account_blockers: tuple[str, ...]
    source_evidence: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


@dataclass(frozen=True)
class ReadinessAudit:
    sequence: int
    decision_id: str
    checked_at_utc: str
    outcome: str
    reasons: tuple[str, ...]
    inputs: ReadinessInputs | None
    preceding_inputs_complete: bool
    shutdown_source_evidence: dict[str, JsonValue] | None = None

    @property
    def source_evidence(self) -> dict[str, JsonValue] | None:
        return self.inputs.source_evidence if self.inputs else self.shutdown_source_evidence


_EVIDENCE_TABLE = """
    CREATE TABLE IF NOT EXISTS readiness_evidence (
        sequence INTEGER PRIMARY KEY REFERENCES checks(sequence),
        payload TEXT NOT NULL,
        sha256 TEXT NOT NULL
    )
"""
_REASONS = TypeAdapter(tuple[str, ...])
_SHUTDOWN_SOURCE = TypeAdapter(dict[str, JsonValue])


def _input_clock(at: datetime | None) -> str | None:
    if at is None:
        return None
    try:
        return utc(at).isoformat()
    except ValueError:
        # A malformed health clock must still produce a reproducible denial.
        return at.isoformat()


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


def _evaluate(
    inputs: ReadinessInputs, *, previous: datetime | None, halt_latched: bool, duplicate: bool
) -> tuple[str, tuple[str, ...]]:
    now = utc(pd.Timestamp(inputs.checked_at_utc))
    try:
        sample = HealthSample(
            now,
            inputs.connected,
            pd.Timestamp(inputs.data_event_at) if inputs.data_event_at is not None else None,
            pd.Timestamp(inputs.data_available_at)
            if inputs.data_available_at is not None
            else None,
            pd.Timestamp(inputs.heartbeat_at) if inputs.heartbeat_at is not None else None,
        )
        failures = health_failures(
            sample, max_data_age=inputs.max_data_age, max_heartbeat_age=inputs.max_heartbeat_age
        )
    except ValueError:
        failures = ("invalid_health_evidence",)
    if inputs.operator_halt:
        failures += ("operator_halt",)
    if previous is not None and now < previous:
        failures += ("clock_regressed",)
    if halt_latched:
        return "blocked", ("halt_latched", *failures)
    if failures:
        return "halted", failures
    if duplicate:
        return "blocked", ("duplicate_decision",)
    blockers = (
        tuple(
            reason
            for reason in (inputs.session_blocker, inputs.exchange_blocker)
            if reason is not None
        )
        + inputs.account_blockers
    )
    return ("blocked", blockers) if blockers else ("ready", ())


def _evidence_digest(run_id, sequence, decision_id, checked_at, outcome, reasons, payload):
    envelope = json.dumps(
        [run_id, sequence, decision_id, checked_at, outcome, reasons, payload],
        separators=(",", ":"),
    )
    return sha256(envelope.encode()).hexdigest()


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
        with (
            stage_new_journal(journal.path) as staged,
            closing(cls(staged, run_id)._connect()) as connection,
            connection,
        ):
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
            connection.execute(_EVIDENCE_TABLE)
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

    def _append_check(self, connection, decision_id, checked_at, outcome, reasons, payload):
        sequence = connection.execute(
            "INSERT INTO checks (decision_id, checked_at, outcome, reasons) VALUES (?, ?, ?, ?)",
            (decision_id, checked_at, outcome, json.dumps(reasons)),
        ).lastrowid
        if payload is not None:
            connection.execute(_EVIDENCE_TABLE)
            digest = _evidence_digest(
                self.run_id, sequence, decision_id, checked_at, outcome, reasons, payload
            )
            connection.execute(
                "INSERT INTO readiness_evidence (sequence, payload, sha256) VALUES (?, ?, ?)",
                (sequence, payload, digest),
            )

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
        return utc(pd.Timestamp(rows[0][0])), tuple(json.loads(rows[0][2]))

    def record_shutdown(
        self, shutdown_id: str, *, at: datetime, source_evidence: dict[str, JsonValue] | None = None
    ) -> datetime:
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
            if last and now < utc(pd.Timestamp(last[0])):
                reasons.append("clock_regressed")
            payload = (
                _SHUTDOWN_SOURCE.dump_json(source_evidence).decode()
                if source_evidence is not None
                else None
            )
            self._append_check(
                connection, f"shutdown:{shutdown_id}", now.isoformat(), "halted", reasons, payload
            )
        return now

    def shutdown_evidence(self, shutdown_id: str) -> tuple[datetime, tuple[str, ...]] | None:
        """Retrieve the committed shutdown event for this run and identifier."""
        if not shutdown_id.strip():
            raise ValueError("Shutdown identifier is required")
        with committed_snapshot(self._connect) as connection:
            self._require_identity(connection)
            return self._shutdown_record(connection, shutdown_id)

    def audit(self, decision_id: str | None = None) -> tuple[ReadinessAudit, ...]:
        """Recompute all committed attempts or those for one decision identifier."""
        if decision_id is not None and (not decision_id.strip() or decision_id == "shutdown:"):
            raise ValueError("A journal decision identifier is required")
        with committed_snapshot(self._connect) as connection:
            self._require_identity(connection)
            has_evidence = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'readiness_evidence'"
            ).fetchone()
            evidence = "e.payload, e.sha256" if has_evidence else "NULL, NULL"
            join = "LEFT JOIN readiness_evidence e USING (sequence)" if has_evidence else ""
            prefix_filter = ""
            parameters = ()
            if decision_id is not None:
                prefix_filter = (
                    "WHERE c.sequence <= (SELECT MAX(sequence) FROM checks WHERE decision_id = ?)"
                )
                parameters = (decision_id,)
            rows = connection.execute(
                f"""
                SELECT c.sequence, c.decision_id, c.checked_at, c.outcome, c.reasons, {evidence}
                FROM checks c {join}
                {prefix_filter}
                ORDER BY c.sequence
                """,
                parameters,
            ).fetchall()

        previous, latched, seen = None, False, set()
        complete, attempts = True, []
        for index, (sequence, name, checked_at, outcome, encoded, payload, digest) in enumerate(
            rows, 1
        ):
            if sequence != index:
                raise ValueError("Readiness journal sequence has a gap")
            now = utc(pd.Timestamp(checked_at))
            reasons = _REASONS.validate_json(encoded, strict=True)
            if payload is not None and digest != _evidence_digest(
                self.run_id, sequence, name, checked_at, outcome, reasons, payload
            ):
                raise ValueError(f"Readiness evidence hash disagrees at sequence {sequence}")
            inputs = None
            shutdown_source = None
            if name.startswith("shutdown:"):
                expected = ("session_shutdown",)
                if previous is not None and now < previous:
                    expected += ("clock_regressed",)
                if (outcome, reasons) != ("halted", expected) or name in seen:
                    raise ValueError(f"Invalid scheduled shutdown at journal sequence {sequence}")
                if payload is not None:
                    shutdown_source = _SHUTDOWN_SOURCE.validate_json(payload, strict=True)
            elif payload is not None:
                inputs = ReadinessInputs.model_validate_json(payload, strict=True)
                if inputs.checked_at_utc != checked_at or (outcome, reasons) != _evaluate(
                    inputs, previous=previous, halt_latched=latched, duplicate=name in seen
                ):
                    raise ValueError(f"Readiness evidence does not reproduce sequence {sequence}")
            if decision_id is None or name == decision_id:
                attempts.append(
                    ReadinessAudit(
                        sequence,
                        name,
                        checked_at,
                        outcome,
                        reasons,
                        inputs,
                        complete,
                        shutdown_source,
                    )
                )
            if payload is None and not name.startswith("shutdown:"):
                complete = False
            previous, latched = now, latched or outcome == "halted"
            seen.add(name)
        return tuple(attempts)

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
        source_evidence: dict[str, JsonValue] | None = None,
    ) -> Readiness:
        if not decision_id.strip():
            raise ValueError("Decision identifier is required")
        if decision_id.startswith("shutdown:"):
            raise ValueError("Use record_shutdown for shutdown identifiers")
        try:
            now = utc(sample.at)
        except ValueError:
            return Readiness(False, ("invalid_check_time",))
        checked_at = now.isoformat()
        inputs = ReadinessInputs(
            version=1,
            checked_at_utc=checked_at,
            connected=sample.connected,
            data_event_at=_input_clock(sample.data_event_at),
            data_available_at=_input_clock(sample.data_available_at),
            heartbeat_at=_input_clock(sample.heartbeat_at),
            max_data_age=max_data_age,
            max_heartbeat_age=max_heartbeat_age,
            operator_halt=operator_halt,
            session_blocker=session_blocker,
            exchange_blocker=exchange_blocker,
            account_blockers=account_blockers,
            source_evidence=source_evidence,
        )
        payload = inputs.model_dump_json()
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
                prior_halt = connection.execute(
                    "SELECT 1 FROM checks WHERE outcome = 'halted' LIMIT 1"
                ).fetchone()
                duplicate = connection.execute(
                    "SELECT 1 FROM checks WHERE decision_id = ? LIMIT 1", (decision_id,)
                ).fetchone()
                outcome, reasons = _evaluate(
                    inputs,
                    previous=utc(pd.Timestamp(last[0])) if last else None,
                    halt_latched=prior_halt is not None,
                    duplicate=duplicate is not None,
                )
                self._append_check(connection, decision_id, checked_at, outcome, reasons, payload)
            return Readiness(outcome == "ready", reasons)
        except (sqlite3.Error, ValueError):
            return Readiness(False, ("journal_unavailable",))
