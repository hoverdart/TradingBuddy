import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta

from buddycore.halt import HaltJournal, HealthSample
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_session_control import (
    SyntheticSessionClock,
    check_synthetic_session,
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
    summer = SyntheticSessionClock.for_date(date(2026, 7, 6))
    assert summer.shutdown_due_at == datetime(2026, 7, 6, 19, 53, tzinfo=UTC)

    missing_path = tmp_path / "missing-halt.sqlite"
    unavailable = check_synthetic_session(
        HaltJournal(missing_path, "missing"), NORMAL, "due", healthy(due), **LIMITS
    )
    assert unavailable.readiness.reasons == ("scheduled_shutdown_unverified",)
    assert not missing_path.exists()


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
