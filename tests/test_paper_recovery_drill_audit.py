import fcntl
import json
import signal
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_paper_recovery_drill as drill  # noqa: E402


@pytest.fixture
def evidence(tmp_path):
    account, broker_id = "fake-dedicated", "fixture-order"
    intent = {
        "client_order_id": "tb-recovery-001",
        "symbol": "XLF",
        "side": "buy",
        "type": "limit",
        "time_in_force": "ioc",
        "qty": "2",
        "limit_price": "50.00",
    }

    def at(second):
        return f"2026-12-07T15:30:{second:02}+00:00"

    state = {
        "broker_id": broker_id,
        "status": "canceled",
        "filled_shares": "1",
        "unfilled_shares": "1",
        "cash": "950.00",
        "fills": {},
        "open_orders": 0,
        "entry_allowed": False,
    }
    state["fills"]["fixture-fill"] = {
        "id": "fixture-fill",
        "order_id": broker_id,
        "symbol": "XLF",
        "side": "buy",
        "qty": "1",
        "price": "50.00",
    }
    with closing(sqlite3.connect(tmp_path / "intent.sqlite")) as db, db:
        db.execute("CREATE TABLE events (seq INTEGER PRIMARY KEY, kind, payload)")
        db.executemany(
            "INSERT INTO events(kind, payload) VALUES(?, ?)",
            [
                (
                    "intent",
                    json.dumps(
                        {"at": at(0), "account": account, "cash": "1000.00", "intent": intent}
                    ),
                ),
                ("reconciled", json.dumps({"at": at(5), **state})),
                ("reconciled", json.dumps({"at": at(6), **state})),
            ],
        )
    with closing(sqlite3.connect(tmp_path / "broker.sqlite")) as db, db:
        db.execute("CREATE TABLE requests (client_id TEXT)")
        db.execute("INSERT INTO requests VALUES(?)", (intent["client_order_id"],))
    for name in ("supervisor.lock", "executor.lock"):
        (tmp_path / name).touch()
    observation = {"status": "partially_filled", "filled_qty": "1", "broker_id": broker_id}
    summary = {
        "status": "partial_fill_crash_reconciled",
        "first_recovery": state,
        "latest_recovery": state,
        "executor_exit": -signal.SIGKILL,
        "submission_requests": 1,
        "duplicate_submissions": 0,
    }
    sections = [
        ("second_executor_denied", 1, {}),
        ("submission_attempt", 2, {"client_order_id": intent["client_order_id"]}),
        ("broker_observation_before_kill", 3, observation),
        ("executor_killed", 4, {"exit_code": -signal.SIGKILL, "acknowledgments_delivered": 0}),
        ("restart_verified", 7, summary),
    ]

    def write():
        (tmp_path / "supervisor.jsonl").write_text(
            "".join(
                json.dumps({"event": event, "utc": at(second), **row}) + "\n"
                for event, second, row in sections
            )
        )

    write()
    return account, observation, summary, write


def test_recovery_cross_checks_two_journals_and_fake_broker_requests(tmp_path, evidence):
    account, *_ = evidence
    sources = ("intent.sqlite", "supervisor.jsonl", "broker.sqlite")
    before = {name: (tmp_path / name).read_bytes() for name in sources}
    result = drill.audit(tmp_path, account, fixture=True)
    assert result["status"] == "partial_fill_recovery_reproduced"
    assert result["committed_recoveries"] == 2
    assert result["submission_attempts_in_supervisor"] == result["fixture_broker_requests"] == 1
    assert result["independent_broker_read"] is False
    assert before == {name: (tmp_path / name).read_bytes() for name in sources}

    with closing(sqlite3.connect(tmp_path / "broker.sqlite")) as db, db:
        db.execute("INSERT INTO requests SELECT client_id FROM requests")
    with pytest.raises(ValueError, match="different request count"):
        drill.audit(tmp_path, account, fixture=True)


def test_canceled_with_a_fill_does_not_prove_a_partial_before_the_kill(tmp_path, evidence):
    account, observation, summary, write = evidence
    observation["status"] = "canceled"
    write()
    with pytest.raises(ValueError, match="verdict disagrees"):
        drill.audit(tmp_path, account, fixture=True)
    summary["status"] = "inconclusive_no_partial_fill_observed_at_kill"
    write()
    assert drill.audit(tmp_path, account, fixture=True)["status"] == "no_partial_fill_observed"


def test_recovery_refuses_conflicting_or_in_flight_evidence(tmp_path, evidence):
    account, _, _, _ = evidence
    with (tmp_path / "executor.lock").open("rb") as active:
        fcntl.flock(active, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            drill.audit(tmp_path, account, fixture=True)
    with closing(sqlite3.connect(tmp_path / "intent.sqlite")) as db, db:
        row = json.loads(db.execute("SELECT payload FROM events WHERE seq=2").fetchone()[0])
        row["filled_shares"] = "0"
        db.execute("UPDATE events SET payload=? WHERE seq=2", (json.dumps(row),))
    with pytest.raises(ValueError, match="committed intent journal"):
        drill.audit(tmp_path, account, fixture=True)
