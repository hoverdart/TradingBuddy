import json
import signal
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from buddycore.halt import HaltJournal, HealthSample, _evidence_digest, health_failures

NOW = datetime(2026, 12, 1, 15, tzinfo=UTC)
LIMITS = {"max_data_age": timedelta(seconds=2), "max_heartbeat_age": timedelta(seconds=5)}


def test_health_gate_checks_age_bounds_and_missing_or_future_inputs():
    on_limit = HealthSample(
        NOW, True, NOW - LIMITS["max_data_age"], NOW, NOW - LIMITS["max_heartbeat_age"]
    )
    assert health_failures(on_limit, **LIMITS) == ()

    bad_data = HealthSample(NOW, False, NOW - timedelta(seconds=3), NOW, None)
    assert health_failures(bad_data, **LIMITS) == (
        "disconnected",
        "stale_data",
        "missing_heartbeat",
    )

    future = HealthSample(NOW, True, NOW, NOW + timedelta(microseconds=1), NOW)
    assert health_failures(future, **LIMITS) == ("future_data",)


def test_recent_receipt_cannot_hide_stale_or_impossible_event_time(tmp_path):
    journal = HaltJournal.initialize(tmp_path / "halt.sqlite", "drill")
    recent_receipt = HealthSample(NOW, True, NOW - timedelta(seconds=3), NOW, NOW)
    assert journal.check("quote", recent_receipt, **LIMITS).reasons == ("stale_data",)

    impossible_receipt = HealthSample(NOW, True, NOW, NOW - timedelta(microseconds=1), NOW)
    assert health_failures(impossible_receipt, **LIMITS) == ("available_before_event",)
    missing_event = HealthSample(NOW, True, None, NOW, NOW)
    assert health_failures(missing_event, **LIMITS) == ("missing_data",)


def test_reopening_missing_wrong_or_corrupt_journal_denies_readiness(tmp_path):
    path = tmp_path / "halt.sqlite"
    healthy = HealthSample(NOW, True, NOW, NOW, NOW)
    assert HaltJournal(path, "drill").check("a", healthy, **LIMITS).reasons == (
        "journal_unavailable",
    )
    assert not path.exists()
    HaltJournal.initialize(path, "drill")
    with pytest.raises(FileExistsError):
        HaltJournal.initialize(path, "drill")
    assert HaltJournal(path, "another-run").check("a", healthy, **LIMITS).reasons == (
        "journal_run_mismatch",
    )
    path.write_bytes(b"unreadable journal")
    assert HaltJournal(path, "drill").check("a", healthy, **LIMITS).reasons == (
        "journal_unavailable",
    )


def test_concurrent_reviews_deny_duplicate_and_operator_halt_latches(tmp_path):
    journal = HaltJournal.initialize(tmp_path / "halt.sqlite", "drill")
    healthy = HealthSample(NOW, True, NOW, NOW, NOW)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: journal.check("same", healthy, **LIMITS), range(2)))
    assert sum(result.allowed for result in results) == 1
    assert ("duplicate_decision",) in [result.reasons for result in results]
    assert journal.check("stop", healthy, operator_halt=True, **LIMITS).reasons == (
        "operator_halt",
    )
    assert journal.check("later", healthy, **LIMITS).reasons == ("halt_latched",)


def test_backward_clock_latches_halt_across_reopening(tmp_path):
    path = tmp_path / "halt.sqlite"
    journal = HaltJournal.initialize(path, "drill")
    healthy = HealthSample(NOW, True, NOW, NOW, NOW)
    assert journal.check("a", healthy, **LIMITS).allowed
    earlier = NOW - timedelta(microseconds=1)
    rolled_back = HealthSample(earlier, True, earlier, earlier, earlier)
    assert journal.check("b", rolled_back, **LIMITS).reasons == ("clock_regressed",)
    assert HaltJournal(path, "drill").check("c", healthy, **LIMITS).reasons == ("halt_latched",)


def test_regressed_shutdown_still_latches_and_retains_the_clock_failure(tmp_path):
    journal = HaltJournal.initialize(tmp_path / "halt.sqlite", "drill")
    healthy = HealthSample(NOW, True, NOW, NOW, NOW)
    assert journal.check("initial", healthy, **LIMITS).allowed
    shutdown_at = NOW - timedelta(seconds=1)
    assert journal.record_shutdown("daily", at=shutdown_at) == shutdown_at
    assert journal.shutdown_evidence("daily") == (
        shutdown_at,
        ("session_shutdown", "clock_regressed"),
    )
    assert journal.check("next", healthy, **LIMITS).reasons == ("halt_latched",)
    with pytest.raises(ValueError, match="Use record_shutdown"):
        journal.check("shutdown:daily", healthy, **LIMITS)


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="requires a process-kill signal")
def test_committed_disconnect_halt_survives_sigkill_and_two_restarts(tmp_path):
    path = tmp_path / "halt.sqlite"
    HaltJournal.initialize(path, "drill")
    code = """
import json
import os
import signal
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from buddycore.halt import HaltJournal, HealthSample

path, stage = sys.argv[1:]
now = datetime(2026, 12, 1, 15, tzinfo=UTC)
journal = HaltJournal(Path(path), "drill")
limits = {"max_data_age": timedelta(seconds=2), "max_heartbeat_age": timedelta(seconds=5)}
healthy = HealthSample(now, True, now, now, now)
if stage == "crash":
    assert journal.check("before-fault", healthy, **limits).allowed
    result = journal.check("fault", HealthSample(now, False, now, now, now), **limits)
    assert not result.allowed and result.reasons == ("disconnected",)
    os.kill(os.getpid(), signal.SIGKILL)
else:
    result = journal.check(stage, healthy, **limits)
    print(json.dumps({"allowed": result.allowed, "reasons": result.reasons}))
"""
    command = [sys.executable, "-c", code, str(path)]
    crashed = subprocess.run([*command, "crash"], capture_output=True, timeout=10, check=False)
    assert crashed.returncode == -signal.SIGKILL, crashed.stderr.decode()
    for stage in ("restart-first", "restart-second"):
        restarted = subprocess.run([*command, stage], capture_output=True, timeout=10, check=True)
        assert json.loads(restarted.stdout) == {"allowed": False, "reasons": ["halt_latched"]}
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute(
            "SELECT outcome, reasons FROM checks ORDER BY sequence"
        ).fetchall()
    assert [(outcome, json.loads(reasons)) for outcome, reasons in rows] == [
        ("ready", []),
        ("halted", ["disconnected"]),
        ("blocked", ["halt_latched"]),
        ("blocked", ["halt_latched"]),
    ]
    cli = Path(__file__).resolve().parents[1] / "scripts/audit_synthetic_readiness.py"
    audit = subprocess.run(
        [
            sys.executable,
            str(cli),
            "--halt-journal",
            str(path),
            "--run-id",
            "drill",
            "--decision-id",
            "fault",
        ],
        capture_output=True,
        timeout=10,
        check=True,
    )
    report = json.loads(audit.stdout)
    assert report["status"] == "verified"
    (attempt,) = report["attempts"]
    assert (attempt["outcome"], attempt["reasons"]) == ("halted", ["disconnected"])
    assert attempt["inputs"]["connected"] is False
    assert attempt["inputs"]["max_data_age"] == "PT2S"
    (restart,) = HaltJournal(path, "drill").audit("restart-second")
    assert restart.preceding_inputs_complete and restart.reasons == ("halt_latched",)


def test_audit_preserves_blockers_and_attempt_order_and_rejects_a_rehashed_claim(tmp_path):
    path = tmp_path / "halt.sqlite"
    journal = HaltJournal.initialize(path, "drill")
    healthy = HealthSample(NOW, True, NOW, NOW, NOW)
    blockers = ("outside_entry_minute", "exchange_halt", "open_order_present")
    assert (
        journal.check(
            "entry",
            healthy,
            **LIMITS,
            session_blocker=blockers[0],
            exchange_blocker=blockers[1],
            account_blockers=blockers[2:],
        ).reasons
        == blockers
    )
    assert journal.check("entry", healthy, **LIMITS).reasons == ("duplicate_decision",)
    journal.record_shutdown("daily", at=NOW)
    assert journal.check("entry", healthy, **LIMITS).reasons == ("halt_latched",)
    attempts = HaltJournal(path, "drill").audit("entry")
    assert [item.sequence for item in attempts] == [1, 2, 4]
    assert [item.reasons for item in attempts] == [
        blockers,
        ("duplicate_decision",),
        ("halt_latched",),
    ]
    assert all(item.inputs is not None and item.preceding_inputs_complete for item in attempts)
    run_attempts = journal.audit()
    assert [(item.sequence, item.decision_id) for item in run_attempts] == [
        (1, "entry"),
        (2, "entry"),
        (3, "shutdown:daily"),
        (4, "entry"),
    ]
    assert tuple(item for item in run_attempts if item.decision_id == "entry") == attempts

    with closing(sqlite3.connect(path)) as connection, connection:
        (payload,) = connection.execute(
            "SELECT payload FROM readiness_evidence WHERE sequence = 2"
        ).fetchone()
        rewritten = _evidence_digest("drill", 2, "entry", NOW.isoformat(), "ready", (), payload)
        connection.execute("UPDATE checks SET outcome = 'ready', reasons = '[]' WHERE sequence = 2")
        connection.execute(
            "UPDATE readiness_evidence SET sha256 = ? WHERE sequence = 2", (rewritten,)
        )
    with pytest.raises(ValueError, match="does not reproduce sequence 2"):
        journal.audit("entry")
    with pytest.raises(ValueError, match="does not reproduce sequence 2"):
        journal.audit()


def test_readiness_outcome_cannot_commit_without_its_inputs(tmp_path):
    path = tmp_path / "halt.sqlite"
    journal = HaltJournal.initialize(path, "drill")
    healthy = HealthSample(NOW, True, NOW, NOW, NOW)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("""
            CREATE TRIGGER interrupt_evidence BEFORE INSERT ON readiness_evidence
            BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END
            """)
    assert journal.check("entry", healthy, **LIMITS).reasons == ("journal_unavailable",)
    assert journal.audit("entry") == ()
    with pytest.raises(sqlite3.IntegrityError, match="simulated write failure"):
        journal.record_shutdown("scheduled", at=NOW, source_evidence={"fixture": "calendar"})
    assert journal.shutdown_evidence("scheduled") is None
    with closing(sqlite3.connect(path)) as connection, connection:
        assert connection.execute("SELECT COUNT(*) FROM checks").fetchone() == (0,)
        connection.execute("DROP TRIGGER interrupt_evidence")
    assert journal.check("entry", healthy, **LIMITS).allowed
    (attempt,) = journal.audit("entry")
    assert attempt.inputs is not None and attempt.outcome == "ready"


def test_legacy_records_remain_visible_with_incomplete_audit_history(tmp_path):
    path = tmp_path / "halt.sqlite"
    journal = HaltJournal.initialize(path, "drill")
    healthy = HealthSample(NOW, True, NOW, NOW, NOW)
    assert journal.check("legacy", healthy, **LIMITS).allowed
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("DROP TABLE readiness_evidence")
    reopened = HaltJournal(path, "drill")
    original = path.read_bytes()
    (old,) = reopened.audit("legacy")
    assert old.inputs is None and old.outcome == "ready"
    assert path.read_bytes() == original
    assert reopened.check("new", healthy, **LIMITS).allowed
    (new,) = reopened.audit("new")
    assert new.inputs is not None and not new.preceding_inputs_complete
    assert reopened.audit() == (old, new)


def test_readiness_audit_replays_nanosecond_health_and_journal_clocks(tmp_path):
    path = tmp_path / "halt.sqlite"
    journal = HaltJournal.initialize(path, "drill")
    cutoff = pd.Timestamp(NOW) + pd.Timedelta(nanoseconds=1)
    at_limit = cutoff - LIMITS["max_data_age"]
    first = HealthSample(cutoff, True, at_limit, cutoff, cutoff)
    assert journal.check("boundary", first, **LIMITS).allowed
    earlier = HealthSample(NOW, True, NOW, NOW, NOW)
    assert journal.check("regression", earlier, **LIMITS).reasons == ("clock_regressed",)

    reopened = HaltJournal(path, "drill")
    (record,) = reopened.audit("regression")
    assert record.preceding_inputs_complete and record.reasons == ("clock_regressed",)
    (boundary,) = reopened.audit("boundary")
    assert boundary.inputs is not None and boundary.inputs.data_event_at == at_limit.isoformat()
