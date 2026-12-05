import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_forward_snapshot_availability as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402


def snapshot_rows(terminal, manifest):
    return {
        "bars": {
            "XLF": {
                "status": "by_scheduled_check",
                "terminal_page_received_at_utc": terminal.isoformat(),
                "manifest_sha256": manifest,
            },
            "SPY": {"status": "missing", "terminal_page_received_at_utc": None},
        },
        "calendar_quotes": {
            role: {"status": "missing", "terminal_page_received_at_utc": None}
            for role in observer.health.WINDOWS
        },
    }


def publish(root, monkeypatch, day, slot, started, available, snapshots):
    path = observer.receipt_folder(root, day) / f"{slot}.json"
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(
        path,
        {
            "session_date_et": day.isoformat(),
            "slot": slot,
            "check_started_at_utc": started.isoformat(),
            "scheduled_coverage_check_at_utc": observer.scheduled_check(day).isoformat(),
            "snapshots": snapshots,
        },
    )
    return path


def test_terminal_receipt_and_local_verification_use_separate_clocks(tmp_path, monkeypatch):
    day = min(observer.PILOT)
    cutoff = observer.scheduled_check(day)
    terminal = cutoff - timedelta(minutes=45)
    original, revised = "aa" * 32, "bb" * 32
    publish(
        tmp_path,
        monkeypatch,
        day,
        "before_coverage",
        cutoff - timedelta(seconds=2),
        cutoff,
        snapshot_rows(terminal, original),
    )
    after = cutoff + timedelta(minutes=6)
    publish(
        tmp_path,
        monkeypatch,
        day,
        "after_coverage",
        after - timedelta(seconds=2),
        after,
        snapshot_rows(terminal, revised),
    )
    assert observer.audit(tmp_path, day, cutoff - timedelta(microseconds=1))["observations"] == {}
    at_cutoff = observer.audit(tmp_path, day, cutoff)["verified_snapshot_versions"]["bars"]
    assert at_cutoff["XLF"].keys() == {original}
    assert at_cutoff["XLF"][original]["verification_available_by_scheduled_check"]
    assert at_cutoff["XLF"][original]["terminal_page_received_at_utc"] == terminal.isoformat()
    later = observer.audit(tmp_path, day, after)["verified_snapshot_versions"]["bars"]
    assert later["XLF"][original] == at_cutoff["XLF"][original]
    assert later["XLF"][revised]["first_verification_available_at_utc"] == after.isoformat()
    assert not later["XLF"][revised]["verification_available_by_scheduled_check"]
    assert "SPY" not in later


def test_snapshot_observation_rejects_download_after_verification_start(tmp_path, monkeypatch):
    day = min(observer.PILOT)
    cutoff = observer.scheduled_check(day)
    path = publish(
        tmp_path,
        monkeypatch,
        day,
        "before_coverage",
        cutoff - timedelta(seconds=2),
        cutoff,
        snapshot_rows(cutoff - timedelta(seconds=1), "aa" * 32),
    )
    assert (
        json.loads(path.read_bytes())["snapshots"]["bars"]["XLF"]["status"] == "by_scheduled_check"
    )
    with pytest.raises(ValueError, match="disagrees with its terminal receipt"):
        observer.audit(tmp_path, day, cutoff)
    assert observer.due_slot(observer.scheduled_check(date(2026, 12, 4))) is None


def test_snapshot_checks_cover_both_pilot_weeks_at_the_same_eastern_session_dates():
    for day in (7, 11, 14, 18):
        cutoff = observer.scheduled_check(date(2026, 12, day))
        assert observer.due_slot(cutoff - timedelta(minutes=45)) == "after_collection"
        assert observer.due_slot(cutoff - timedelta(minutes=10)) == "before_coverage"
        assert observer.due_slot(cutoff) is None
        assert observer.due_slot(cutoff + timedelta(minutes=5)) == "after_coverage"
        assert observer.due_slot(cutoff + timedelta(minutes=65)) == "after_recovery"
    for day in (6, 12, 13, 19, 21):
        cutoff = observer.scheduled_check(date(2026, 12, day))
        assert observer.due_slot(cutoff - timedelta(minutes=10)) is None
