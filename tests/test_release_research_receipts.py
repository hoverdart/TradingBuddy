import importlib
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest


@pytest.fixture
def monitor(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("check_release_research_receipts")


def test_release_registry_matches_declared_seasons_and_starts_pending(monitor, tmp_path):
    checks = monitor.scheduled_checks()
    keys = {(entry.case, entry.day, entry.name) for entry in checks}
    assert len(keys) == len(checks)
    assert {entry.case for entry in checks} == {"C20", "C21", "C22", "C23", "C24", "C25"}
    assert Counter(entry.name for entry in checks if entry.case == "C20") == {
        "eia_crude": 6,
        "matched_inputs": 6,
        "iex_release": 6,
        "iex_comparison": 6,
    }
    assert ("C21", date(2026, 12, 8), "seasonal_primary") in keys
    assert ("C21", date(2026, 12, 9), "seasonal_backup") in keys
    assert ("C22", date(2026, 12, 16), "iex_release") in keys
    assert ("C24", date(2026, 12, 9), "iex_release_samples") in keys
    assert ("C25", date(2026, 12, 8), "nfib") in keys
    assert ("C25", date(2026, 12, 8), "iex_opening_history") in keys
    assert all(entry.deadline < monitor.audit_clock(entry.day) for entry in checks)

    cutoff = datetime(2026, 12, 6, 1, tzinfo=UTC)
    values = monitor.audit(tmp_path.resolve(), checks, cutoff)["checks"]
    assert {item["status"] for item in values} == {"pending"}
    assert not list(tmp_path.iterdir())


def test_audit_keeps_a_verified_edition_distinct_from_a_verified_pair(monitor, tmp_path):
    day = date(2026, 12, 8)
    cutoff = monitor.audit_clock(day)
    deadline = cutoff - timedelta(hours=1)
    observation = {
        "status": "verified",
        "available_at_utc": deadline.isoformat(),
        "published_by_deadline": False,
        "macro_value": "not in the coverage receipt",
    }
    report = {"attempts": {"plus-1m": {"status": "source_unavailable"}, "plus-6m": observation}}

    def failed(*_):
        raise ValueError("test archive checksum differed")

    checks = [
        monitor.Check("C25", day, "nfib", deadline, failed),
        monitor.Check(
            "C25",
            day,
            "bls_productivity",
            deadline,
            lambda _, clock: monitor.published_attempts(
                report, clock, deadline, match="revision_percentage_points"
            ),
        ),
    ]
    error, unpaired = monitor.audit(tmp_path.resolve(), checks, cutoff)["checks"]
    assert error["status"] == "invalid_archive"
    assert unpaired["status"] == "pair_unverified"
    assert unpaired["verified_editions"] == 1 and unpaired["verified_pairs"] == 0
    assert unpaired["first_verified_at_utc"] is None
    assert not unpaired["attempts"]["plus-6m"]["published_by_deadline"]
    assert "macro_value" not in unpaired["attempts"]["plus-6m"]
    observation["revision_percentage_points"] = {"test": "1.0"}
    paired = monitor.audit(tmp_path.resolve(), checks, cutoff)["checks"][1]
    assert paired["status"] == "pair_verified" and paired["verified_pairs"] == 1


def test_scheduled_audit_retains_a_time_bound_receipt_for_the_selected_day(
    monitor, tmp_path, monkeypatch, capsys
):
    root = tmp_path.resolve()
    day = date(2026, 12, 8)
    at = monitor.audit_clock(day)
    tick = timedelta(microseconds=1)
    publication = importlib.import_module("opening_receipt_publication")
    actual = at - tick

    def read(_root, when):
        assert when == at
        return {"status": "unverified"}

    checks = [
        monitor.Check("C24", date(2026, 12, 9), "publisher", at + timedelta(days=1), read),
        monitor.Check("C25", day, "bls_productivity", at, read),
    ]
    monkeypatch.setattr(monitor, "scheduled_checks", lambda: checks)
    monkeypatch.setattr(monitor, "now_utc", lambda: actual)
    monkeypatch.setattr(publication, "now_utc", lambda: actual + tick)
    monkeypatch.setattr(
        sys, "argv", ["check_release_research_receipts.py", "run-due", "--root", str(root)]
    )
    assert monitor.main() == 0
    assert json.loads(capsys.readouterr().out) == {"status": "outside_audit_window"}
    assert not (root / monitor.ARCHIVE).exists()

    actual = at
    assert monitor.main() == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["check_statuses"] == {"unverified": 1}
    archive = root / reply["archive"]
    assert publication.read_timed_report(archive, at) is None
    raw, available = publication.read_timed_report(archive, at + tick)
    assert available == at + tick
    recorded = json.loads(raw)
    assert [row["session_date_et"] for row in recorded["checks"]] == [day.isoformat()]
    assert recorded["as_of_utc"] == at.isoformat()
