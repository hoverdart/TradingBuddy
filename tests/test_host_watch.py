import json
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drills.host_watch import Watch, reachable  # noqa: E402


def test_loss_and_recovery_survive_service_restart(tmp_path):
    path = tmp_path / "events.sqlite"
    with sqlite3.connect(path) as db:
        watch = Watch(db, None)
        watch.observe(True, "ok", 0, 0)
        watch.observe(False, "loss", 1, 2)
        watch.observe(True, "ok", 3, 3)
        watch.observe(False, "loss", 5, 6)
        watch.observe(False, "loss", 8, 9.99)
        assert watch.state == "reachable"
        watch.observe(False, "loss", 10, 10)
        watch.observe(False, "loss", 20, 21)
    with sqlite3.connect(path) as db:
        watch = Watch(db, None)
        watch.observe(False, "loss", 0, 1)
        watch.observe(False, "loss", 6, 7)
        watch.observe(True, "ok", 8, 8.1)
        watch.observe(True, "ok", 11, 11.1)
        records = [
            json.loads(row[0]) for row in db.execute("SELECT record FROM events ORDER BY seq")
        ]
        assert [row["event"] for row in records] == [
            "MAC_REACHABLE",
            "ALERT_MAC_UNREACHABLE",
            "MAC_REACHABILITY_RESTORED",
        ]
        assert records[1]["failed_probe_seconds"] == 5


def test_never_seen_host_can_alert():
    with sqlite3.connect(":memory:") as db:
        watch = Watch(db, None)
        watch.observe(False, "timeout", 0, 3)
        watch.observe(False, "timeout", 5, 8)
        assert watch.state == "unreachable"


def test_local_probe_deadline(monkeypatch):
    def timeout(cmd, *, capture_output, timeout, check):
        assert cmd[-3:] == ["-I", "lo", "SVs-Mac-Pro.local"]
        assert timeout == 3
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert reachable("lo") == (False, "probe timeout")
