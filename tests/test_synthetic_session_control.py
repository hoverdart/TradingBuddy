import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from buddycore.halt import HaltJournal, HealthSample, _evidence_digest
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_session_control import (
    SyntheticSessionClock,
    check_synthetic_session,
    verify_synthetic_session_sources,
)
from tradingbuddy.research.synthetic_shutdown import check_synthetic_shutdown

NORMAL = date(2026, 12, 4)
EARLY = date(2026, 12, 24)
LIMITS = {"max_data_age": timedelta(seconds=2), "max_heartbeat_age": timedelta(seconds=5)}


def healthy(at):
    return HealthSample(at, True, at, at, at)


def test_regular_and_closed_days_use_the_existing_entry_clock(tmp_path):
    journal = HaltJournal.initialize(tmp_path / "normal.sqlite", "normal")
    before_opening_window = datetime(2026, 12, 4, 14, 59, tzinfo=UTC)
    opening_window = datetime(2026, 12, 4, 15, tzinfo=UTC)
    entry_cutoff = datetime(2026, 12, 4, 20, 30, tzinfo=UTC)
    due = datetime(2026, 12, 4, 20, 53, tzinfo=UTC)

    before = check_synthetic_session(
        journal, NORMAL, "before", healthy(before_opening_window), **LIMITS
    )
    assert before.readiness.reasons == ("outside_entry_minute",)
    first = check_synthetic_session(journal, NORMAL, "first", healthy(opening_window), **LIMITS)
    assert first.readiness.allowed
    off_minute = pd.Timestamp(opening_window) + pd.Timedelta(nanoseconds=1)
    late = check_synthetic_session(journal, NORMAL, "off-minute", healthy(off_minute), **LIMITS)
    assert late.readiness.reasons == ("outside_entry_minute",)
    assert first.clock.shutdown_due_at == due
    at_cutoff = check_synthetic_session(
        journal, NORMAL, "entry-cutoff", healthy(entry_cutoff), **LIMITS
    )
    assert at_cutoff.readiness.reasons == ("outside_entry_minute",)
    assert journal.shutdown_evidence(first.clock.shutdown_id) is None

    # A scheduled timer can latch the halt without an order candidate or data sample.
    assert first.clock.latch_if_due(journal, at=due - timedelta(microseconds=1)) is None
    assert first.clock.latch_if_due(journal, at=due) == due
    assert first.clock.latch_if_due(journal, at=due + timedelta(minutes=1)) == due
    after = check_synthetic_session(journal, NORMAL, "after", healthy(due), **LIMITS)
    assert after.readiness.reasons == ("halt_latched",) and after.halted_at == due

    holiday = HaltJournal.initialize(tmp_path / "holiday.sqlite", "holiday")
    at = datetime(2026, 12, 25, 15, tzinfo=UTC)
    closed = check_synthetic_session(holiday, at.date(), "holiday", healthy(at), **LIMITS)
    assert closed.clock is None and closed.readiness.reasons == ("no_exchange_session",)
    (holiday_attempt,) = holiday.audit("holiday")
    assert verify_synthetic_session_sources(holiday_attempt, holiday)
    summer = SyntheticSessionClock.for_date(date(2026, 7, 6))
    assert summer.shutdown_due_at == datetime(2026, 7, 6, 19, 53, tzinfo=UTC)

    missing_path = tmp_path / "missing-halt.sqlite"
    unavailable = check_synthetic_session(
        HaltJournal(missing_path, "missing"), NORMAL, "due", healthy(due), **LIMITS
    )
    assert unavailable.readiness.reasons == ("scheduled_shutdown_unverified",)
    assert not missing_path.exists()

    for decision_id in (
        "before",
        "first",
        "off-minute",
        "entry-cutoff",
        "after",
        f"shutdown:{first.clock.shutdown_id}",
    ):
        (attempt,) = journal.audit(decision_id)
        assert verify_synthetic_session_sources(attempt, journal)


def test_early_close_restart_latches_without_backdating_and_keeps_account_unknown(tmp_path):
    halt_path = tmp_path / "short.sqlite"
    journal = HaltJournal.initialize(halt_path, "early")
    at = datetime(2026, 12, 24, 15, tzinfo=UTC)
    early = check_synthetic_session(journal, EARLY, "opening-window", healthy(at), **LIMITS)
    clock = early.clock
    assert clock.closing == datetime(2026, 12, 24, 18, tzinfo=UTC)
    assert clock.shutdown_due_at == datetime(2026, 12, 24, 17, 53, tzinfo=UTC)
    assert early.readiness.reasons == ("early_close_entry_skip",)
    assert journal.shutdown_evidence(clock.shutdown_id) is None

    restart_at = clock.closing + timedelta(minutes=1)
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from buddycore.halt import HaltJournal, HealthSample
from tradingbuddy.research.synthetic_session_control import check_synthetic_session

path, session, timestamp = sys.argv[1:]
at = datetime.fromisoformat(timestamp)
result = check_synthetic_session(
    HaltJournal(Path(path), 'early'), date.fromisoformat(session), 'first-restart',
    HealthSample(at, True, at, at, at), max_data_age=timedelta(seconds=2),
    max_heartbeat_age=timedelta(seconds=5),
)
print(json.dumps({'reasons': result.readiness.reasons, 'halted_at': result.halted_at.isoformat()}))
""",
            str(halt_path),
            EARLY.isoformat(),
            restart_at.isoformat(),
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert child.returncode == 0, child.stderr
    assert json.loads(child.stdout) == {
        "reasons": ["halt_latched"],
        "halted_at": restart_at.isoformat(),
    }
    assert journal.shutdown_evidence(clock.shutdown_id) == (restart_at, ("session_shutdown",))

    orders = SyntheticOrderJournal(tmp_path / "missing-orders.sqlite", journal.run_id)
    result = check_synthetic_shutdown(
        journal,
        orders,
        clock.shutdown_id,
        None,
        as_of=restart_at,
        max_snapshot_age=timedelta(seconds=2),
    )
    assert result.state == "account_unverified"
    assert result.held_shares is None and result.open_order_count is None
    restarted = HaltJournal(halt_path, "early")
    assert clock.latch_if_due(restarted, at=restart_at + timedelta(seconds=1)) == restart_at
    assert not orders.path.exists()
    script = Path(__file__).resolve().parents[1] / "scripts/audit_synthetic_readiness.py"
    command = [sys.executable, str(script), "--halt-journal", str(halt_path), "--run-id", "early"]
    for decision_id in ("opening-window", "first-restart", f"shutdown:{clock.shutdown_id}"):
        audit = subprocess.run(
            [*command, "--decision-id", decision_id],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        report = json.loads(audit.stdout)
        assert report["status"] == report["source_status"] == "verified"
        (attempt,) = report["attempts"]
        if decision_id.startswith("shutdown:"):
            assert attempt["checked_at_utc"] == restart_at.isoformat()
            assert (
                attempt["shutdown_source_evidence"]["shutdown_due_at_utc"]
                == clock.shutdown_due_at.isoformat()
            )
    before_audit = halt_path.read_bytes()
    whole = subprocess.run(
        [*command, "--all-decisions"], capture_output=True, text=True, check=True, timeout=10
    )
    report = json.loads(whole.stdout)
    assert report["status"] == report["source_status"] == "verified"
    assert [row["decision_id"] for row in report["attempts"]] == [
        "opening-window",
        f"shutdown:{clock.shutdown_id}",
        "first-restart",
    ]
    assert halt_path.read_bytes() == before_audit


def test_session_audit_rejects_a_rehashed_calendar_row_and_a_premature_timer(tmp_path):
    path = tmp_path / "session.sqlite"
    journal = HaltJournal.initialize(path, "calendar-audit")
    at = datetime(2026, 12, 4, 15, tzinfo=UTC)
    decision = check_synthetic_session(journal, NORMAL, "entry", healthy(at), **LIMITS)
    assert decision.readiness.allowed
    clock = decision.clock
    due = clock.shutdown_due_at
    assert clock.latch_if_due(journal, at=due) == due
    timer_id = f"shutdown:{clock.shutdown_id}"

    with closing(sqlite3.connect(path)) as connection, connection:
        (original, original_hash) = connection.execute(
            "SELECT payload, sha256 FROM readiness_evidence WHERE sequence = 1"
        ).fetchone()
        inputs = json.loads(original)
        inputs["source_evidence"]["clock"]["opening"] = "2026-12-04T14:31:00Z"
        modified = json.dumps(inputs)
        digest = _evidence_digest(
            "calendar-audit", 1, "entry", at.isoformat(), "ready", (), modified
        )
        connection.execute(
            "UPDATE readiness_evidence SET payload = ?, sha256 = ? WHERE sequence = 1",
            (modified, digest),
        )
    (entry,) = journal.audit("entry")
    with pytest.raises(ValueError, match="disagrees with the XNYS calendar"):
        verify_synthetic_session_sources(entry, journal)

    early = (due - timedelta(microseconds=1)).isoformat()
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "UPDATE readiness_evidence SET payload = ?, sha256 = ? WHERE sequence = 1",
            (original, original_hash),
        )
        (proof,) = connection.execute(
            "SELECT payload FROM readiness_evidence WHERE sequence = 2"
        ).fetchone()
        digest = _evidence_digest(
            "calendar-audit", 2, timer_id, early, "halted", ("session_shutdown",), proof
        )
        connection.execute("UPDATE checks SET checked_at = ? WHERE sequence = 2", (early,))
        connection.execute("UPDATE readiness_evidence SET sha256 = ? WHERE sequence = 2", (digest,))
    (timer,) = journal.audit(timer_id)
    with pytest.raises(ValueError, match="did not reproduce at the recorded clock"):
        verify_synthetic_session_sources(timer, journal)


def test_readiness_with_a_legacy_timer_retains_the_latch_and_reports_incomplete_sources(tmp_path):
    journal = HaltJournal.initialize(tmp_path / "legacy.sqlite", "legacy-calendar")
    clock = SyntheticSessionClock.for_date(NORMAL)
    due = clock.shutdown_due_at
    assert journal.record_shutdown(clock.shutdown_id, at=due) == due
    at = due + timedelta(minutes=1)
    decision = check_synthetic_session(journal, NORMAL, "after-upgrade", healthy(at), **LIMITS)
    assert decision.readiness.reasons == ("halt_latched",) and decision.halted_at == due
    (timer,) = journal.audit(f"shutdown:{clock.shutdown_id}")
    assert timer.shutdown_source_evidence is None
    (attempt,) = journal.audit("after-upgrade")
    assert not verify_synthetic_session_sources(attempt, journal)
