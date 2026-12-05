import base64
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


def write_opening_capture(observer, attempt, slot, *, delayed_bar=False):
    attempt.mkdir(parents=True, exist_ok=True)
    launch, start, finish = (
        observer.stamp(slot[key]) for key in ("launch_utc", "start_utc", "capture_deadline_utc")
    )
    channels = ("quotes", "bars", "updatedBars")
    bar = {"T": "b", "S": "XLY", "t": start.isoformat(), "o": 50, "h": 51, "l": 49, "c": 50, "v": 5}
    first_close = start + timedelta(minutes=1)
    quote = {
        "T": "q",
        "S": "XLY",
        "t": (first_close - timedelta(microseconds=1)).isoformat(),
        "bx": "V",
        "ax": "V",
        "bp": 50,
        "ap": 50.01,
        "bs": 100,
        "as": 100,
    }
    messages = [
        (launch, {"T": "success", "msg": "connected"}),
        (launch, {"T": "success", "msg": "authenticated"}),
        (launch, {"T": "subscription", **dict.fromkeys(channels, slot["symbols"])}),
        (first_close, quote),
        (first_close + timedelta(microseconds=int(delayed_bar)), bar),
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
    return finish


def test_census_opening_coverage_checks_archive_and_counts_xly_minutes(
    observer, tmp_path, monkeypatch
):
    slot = observer.plan()
    attempt = tmp_path.resolve()
    finish = write_opening_capture(observer, attempt, slot)
    report = observer.coverage(attempt, slot)
    assert report["status"] == "observed"
    assert report["capture_channels"] == ["quotes", "bars", "updatedBars"]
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
    frame_path = attempt / "frames.jsonl"
    frame_path.write_bytes(frame_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="archive provenance disagrees"):
        observer.status(attempt, slot, available)


def test_census_joint_audit_keeps_exact_source_and_market_boundaries(
    observer, tmp_path, monkeypatch
):
    readout = importlib.import_module("audit_marts_opening_inputs")
    published = importlib.import_module("opening_receipt_publication")
    census = readout.publisher
    root = tmp_path.resolve()
    archive = root / census.ARCHIVE
    day = observer.SESSION.isoformat()
    slot = observer.plan()
    opening = observer.stamp(slot["start_utc"])
    first_close = opening + timedelta(minutes=1)
    tick = timedelta(microseconds=1)
    clock = opening
    monkeypatch.setattr(published, "now_utc", lambda: clock)

    def edition(page, pdf, month, release):
        assert page == pdf and month == census.MONTH and release == census.RELEASE
        return {
            "release_number": "synthetic-edition",
            "ex_auto_current_monthly_change_percent": page.decode(),
            "ex_auto_prior_monthly_change_percent": "0.1",
        }

    monkeypatch.setattr(census, "parse_rolling_release", edition)
    for name, body, publication_at in (
        ("plus-1m", b"0.2", opening),
        ("plus-6m", b"0.3", first_close + tick),
    ):
        folder = archive / "scheduled" / day / name
        start = census.SLOTS[name]
        census.publish(folder / "started.json", {"started_at_utc": start.isoformat()})
        for source, url in census.SOURCES.items():
            census.publish(
                census.receipt_path(folder, source),
                {
                    "url": url,
                    "requested_at_utc": start.isoformat(),
                    "received_at_utc": start.isoformat(),
                    "http_status": 200,
                    "error": None,
                    "body_sha256": sha256(body).hexdigest(),
                    "body": base64.b64encode(body).decode(),
                },
            )
        clock = publication_at
        census.complete(folder, start, clock)

    attempt = archive / "opening-iex" / "scheduled" / day
    finish = write_opening_capture(observer, attempt, slot, delayed_bar=True)
    clock = finish + tick
    observer.publish_timed_report(attempt / "coverage.json", observer.coverage(attempt, slot))
    before_open = readout.audit(root, opening - tick)
    assert before_open["census_at_open"] is None
    assert before_open["census"]["attempts"]["plus-1m"]["status"] == "capture_unpublished"
    before_publication = readout.audit(root, finish)
    assert before_publication["minute_boundary_reconstruction"] == []
    assert before_publication["census_at_open"]["verified_attempts"] == ["plus-1m"]

    result = readout.audit(root, clock)
    assert result["market"]["status"] == "observed"
    assert len(result["census"]["attempts"]["plus-1m"]["observation_sha256"]) == 64
    timeline = result["minute_boundary_reconstruction"]
    assert len(timeline) == 45
    first, second = timeline[:2]
    assert first["cutoff_utc"] == first_close.isoformat()
    assert first["quote_coverage"]["XLY"]["first_receipt_at_utc"] == first_close.isoformat()
    assert first["completed_bar_coverage"]["XLY"]["available_minutes"] == 0
    assert second["completed_bar_coverage"]["XLY"]["available_minutes"] == 1
    assert first["census_at_cutoff"] == {
        "verified_attempts": ["plus-1m"],
        "ex_auto_values_disagree": False,
    }
    assert second["census_at_cutoff"] == {
        "verified_attempts": ["plus-1m", "plus-6m"],
        "ex_auto_values_disagree": True,
    }
    assert timeline[28]["overlapping_release_time_reached"] is False
    assert timeline[29]["overlapping_release_time_reached"] is True

    frame_path = attempt / "frames.jsonl"
    frame_path.write_bytes(frame_path.read_bytes() + b"\n")
    tampered = readout.audit(root, clock)
    assert tampered["minute_boundary_reconstruction"] == []
    assert tampered["market"]["status"] == "invalid_archive"
    assert tampered["census_at_open"] == result["census_at_open"]
