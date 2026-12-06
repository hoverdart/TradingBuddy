import base64
import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_c28_quote_snapshots")


def fixture_plan(observer):
    release = observer.stamp("2026-12-11T15:00:00Z")
    publisher_plan, _ = observer.publisher.plan(
        {
            "status": "verified",
            "scope": "c28_bfs_release_source_feasibility",
            "archive": "fixture",
            "report_sha256": "fixture-sha",
            "available_at_utc": (release - timedelta(days=1)).isoformat(),
            "next_scheduled": {
                "reference_month": "2026-11",
                "release_date_et": "2026-12-11",
                "scheduled_at_utc": release.isoformat(),
            },
        }
    )
    return release, observer.plan(publisher_plan)


def quote(event, *, ask_venue="V"):
    return {
        "t": event.isoformat(),
        "bp": 100,
        "ap": 101,
        "bs": 10,
        "as": 20,
        "bx": "V",
        "ax": ask_venue,
    }


def response(observer, requested, received, quotes):
    body = json.dumps({"quotes": quotes}).encode()
    return {
        "url": observer.URL,
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": 200,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }


def test_c28_quote_event_age_and_venue_are_observed_without_a_strategy_filter(observer):
    release, binding = fixture_plan(observer)
    slot = binding["slots"]["+5s"]
    requested = observer.stamp(slot["request_open_utc"])
    received = requested + timedelta(milliseconds=1)
    assert (
        binding["slots"]["after-final-publisher-window"]["request_open_utc"]
        == "2026-12-11T15:08:05+00:00"
    )
    raw = response(
        observer,
        requested,
        received,
        {"IWM": quote(release - timedelta(seconds=7)), "SPY": quote(requested, ask_venue="Q")},
    )
    report = observer.summarize(raw, binding, slot)
    assert report["status"] == "observed"
    assert report["symbols"]["IWM"]["status"] == "two_sided"
    assert report["symbols"]["IWM"]["age_ms_at_receipt"] == 12001
    assert report["symbols"]["IWM"]["event_relative_to_release"] == "before"
    assert report["symbols"]["SPY"]["status"] == "unexpected_venue"


def test_c28_recovers_a_single_batch_and_aligns_separate_census_and_quote_clocks(
    observer, monkeypatch, tmp_path
):
    publication = importlib.import_module("opening_receipt_publication")
    release, binding = fixture_plan(observer)
    slot = binding["slots"]["+5s"]
    binding["slots"] = {"+5s": slot}
    clock = release - timedelta(minutes=2)
    monkeypatch.setattr(observer, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    monkeypatch.setattr(
        observer.Credentials,
        "from_environment",
        lambda: SimpleNamespace(key="fixture", secret="fixture"),
    )
    requested_urls = []

    def request(url, *, headers):
        nonlocal clock
        assert headers["Cache-Control"] == "no-cache"
        requested_urls.append(url)
        started = clock
        clock += timedelta(milliseconds=2)
        return response(
            observer, started, clock, {symbol: quote(started) for symbol in observer.SYMBOLS}
        )

    monkeypatch.setattr(observer, "request", request)
    folder = tmp_path.resolve() / "scheduled"
    assert observer.run_due(folder, binding, clock) == []
    assert requested_urls == [] and not folder.exists()

    def interrupted(*_):
        raise OSError("synthetic snapshot publication failure")

    clock = observer.stamp(slot["request_open_utc"])
    with monkeypatch.context() as patch:
        patch.setattr(observer, "publish_timed_report", interrupted)
        with pytest.raises(OSError, match="synthetic snapshot publication failure"):
            observer.run_due(folder, binding, clock)

    time_published = release + timedelta(seconds=8)
    clock = release + timedelta(seconds=11)
    assert observer.run_due(folder, binding, clock) == []
    assert requested_urls == [observer.URL]
    census = {"first_verified": {"available_at_utc": time_published.isoformat()}}
    result = observer.readout(folder, binding, clock, census)["snapshots"]["+5s"]
    assert result["status"] == "observed" and not result["published_by_deadline"]
    assert result["available_at_utc"] == clock.isoformat()
    assert result["census_verified_by_quote_receipt"] is False
    assert result["census_verified_by_snapshot_publication"] is True
    earlier = observer.readout(folder, binding, clock - timedelta(microseconds=1), census)
    assert earlier["snapshots"]["+5s"] == {"status": "not_observed"}
