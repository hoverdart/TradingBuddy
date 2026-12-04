import json
import signal
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from buddycore.halt import HaltJournal, HealthSample, health_failures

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
