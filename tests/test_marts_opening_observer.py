import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_marts_opening")


def test_census_opening_plan_uses_existing_research_window(observer, tmp_path):
    slot = observer.plan()
    assert slot["launch_utc"] == "2026-12-16T14:29:00+00:00"
    assert slot["capture_deadline_utc"] == "2026-12-16T15:15:45+00:00"
    assert slot["symbols"] == ["XLY", "SPY"]
    attempt = tmp_path.resolve() / "capture"
    for clock in (observer.stamp(slot["launch_utc"]) - timedelta(seconds=1), observer.RELEASE):
        assert observer.run_due(attempt, slot, clock)["status"] == "outside_capture_window"
    assert not attempt.exists()


def test_census_opening_coverage_checks_archive_and_counts_xly_minutes(
    observer, tmp_path, monkeypatch
):
    slot = observer.plan()
    attempt = tmp_path.resolve()
    launch, start, finish = (
        observer.stamp(slot[key]) for key in ("launch_utc", "start_utc", "capture_deadline_utc")
    )
    channels = ("quotes", "bars", "updatedBars")
    bar = {"T": "b", "S": "XLY", "t": start.isoformat(), "o": 50, "h": 51, "l": 49, "c": 50, "v": 5}
    messages = [
        (launch, {"T": "success", "msg": "connected"}),
        (launch, {"T": "success", "msg": "authenticated"}),
        (launch, {"T": "subscription", **dict.fromkeys(channels, slot["symbols"])}),
        (start + timedelta(minutes=1), bar),
    ]
    frames = "".join(
        json.dumps({"received_at": clock.isoformat(), "raw": json.dumps([msg])}) + "\n"
        for clock, msg in messages
    ).encode()
    frame_path = attempt / "frames.jsonl"
    frame_path.write_bytes(frames)
    (attempt / "manifest.json").write_text(
        json.dumps(
            {
                "mode": "capture",
                "feed": "iex",
                "endpoint": observer.market.URL,
                "session_date_et": slot["session_date_et"],
                "started_at": slot["launch_utc"],
                "finished_at": finish.isoformat(),
                "window_start_at": slot["start_utc"],
                "window_end_at": slot["end_utc"],
                "capture_deadline_at": finish.isoformat(),
                "websockets_version": "synthetic",
                "requested_quotes": slot["symbols"],
                "requested_bars": slot["symbols"],
                "requested_updated_bars": slot["symbols"],
                "frame_count": len(messages),
                "frames_sha256": sha256(frames).hexdigest(),
                "interruption": None,
            }
        )
    )
    report = observer.coverage(attempt, slot)
    assert report["status"] == "observed"
    assert report["capture_channels"] == list(channels)
    assert report["bar_coverage"] == {
        "XLY": {
            "expected_minutes": 45,
            "available_minutes": 1,
            "statuses": {"available": 1, "missing_initial": 44},
        },
        "SPY": {
            "expected_minutes": 45,
            "available_minutes": 0,
            "statuses": {"missing_initial": 45},
        },
    }
    available = finish + timedelta(seconds=1)
    publication = importlib.import_module("opening_receipt_publication")
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    observer.publish_timed_report(attempt / "coverage.json", report)
    assert observer.status(attempt, slot, finish)["status"] == "pending"
    assert observer.status(attempt, slot, available)["status"] == "observed"
    frame_path.write_bytes(frames + b"\n")
    with pytest.raises(ValueError, match="archive provenance disagrees"):
        observer.status(attempt, slot, available)
