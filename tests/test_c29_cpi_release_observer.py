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
    return importlib.import_module("observe_c29_cpi_release")


def test_cpi_release_waits_for_all_series_and_preserves_recovery_clock(
    observer, tmp_path, monkeypatch
):
    publication = importlib.import_module("opening_receipt_publication")
    release = observer.RELEASE
    clock = release - timedelta(minutes=2)
    prior = dict.fromkeys(observer.MONTHS[:-1], "100.000")
    baseline = {
        "sha256": "fixture",
        "available_at_utc": (release - timedelta(days=1)).isoformat(),
        "levels": {name: prior for name in observer.SERIES},
    }
    current = {}
    requests = []

    def request(url, *, headers):
        nonlocal clock
        assert headers == {"Cache-Control": "no-cache"}
        name = next(name for name, expected in observer.SOURCES.items() if url == expected)
        requests.append(name)
        readings = {**prior, **current.get(name, {})}
        row = {
            "seriesID": observer.SERIES[name],
            "data": [
                {"year": month[:4], "period": "M" + month[-2:], "value": value}
                for month, value in reversed(list(readings.items()))
            ],
        }
        body = json.dumps({"status": "REQUEST_SUCCEEDED", "Results": {"series": [row]}}).encode()
        started = clock
        clock += timedelta(milliseconds=1)
        return {
            "url": url,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": clock.isoformat(),
            "http_status": 200,
            "error": None,
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode(),
        }

    def interrupted(*_):
        raise OSError("synthetic publication interruption")

    monkeypatch.setattr(observer, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    monkeypatch.setattr(observer, "request", request)
    folder = tmp_path.resolve() / "scheduled"
    assert observer.run_due(folder, baseline, clock) == []
    assert not requests and not folder.exists()

    clock = release - timedelta(minutes=1)
    assert observer.run_due(folder, baseline, clock) == ["minus-1m"]
    pre_release = observer.readout(folder, baseline, clock)
    assert pre_release["attempts"]["minus-1m"]["status"] == "baseline_observed"
    assert pre_release["first_observed_edition"] is None

    clock = release
    current = {"core": {"2026-11": "100.250"}, "goods": {"2026-11": "100.100"}}
    assert observer.run_due(folder, baseline, clock) == ["scheduled-release"]
    staggered = observer.readout(folder, baseline, clock)
    assert staggered["attempts"]["scheduled-release"]["status"] == "unverified_edition"
    assert "services" in staggered["attempts"]["scheduled-release"]["reason"]
    assert staggered["first_observed_edition"] is None

    clock = release + timedelta(minutes=1)
    current = {**current, "services": {"2026-10": "100.100", "2026-11": "100.400"}}
    with monkeypatch.context() as patch:
        patch.setattr(observer, "publish_timed_report", interrupted)
        with pytest.raises(OSError, match="publication interruption"):
            observer.run_due(folder, baseline, clock)
    assert observer.readout(folder, baseline, clock)["first_observed_edition"] is None

    clock = release + timedelta(minutes=4)
    assert observer.run_due(folder, baseline, clock) == []
    assert requests == list(observer.SERIES) * 3
    first = observer.readout(folder, baseline, clock)["first_observed_edition"]
    assert first["published_by_deadline"] is False
    assert first["available_at_utc"] == clock.isoformat()
    assert first["monthly_change_percent"]["services"] == {"2026-10": "0.1", "2026-11": "0.3"}
    assert first["revised_from_baseline"]["services"] == {
        "2026-10": {"baseline": "100.000", "observed": "100.100"}
    }
    before = clock - timedelta(microseconds=1)
    assert observer.readout(folder, baseline, before)["first_observed_edition"] is None


def test_before_release_sample_ends_at_the_scheduled_clock(observer, monkeypatch, tmp_path):
    report = {
        "started_at_utc": (observer.RELEASE - timedelta(milliseconds=1)).isoformat(),
        "last_source_received_at_utc": observer.RELEASE.isoformat(),
        "receipt_sha256": {},
        "status": "verified",
        "levels": {"core": {"2026-10": "100.000"}},
    }
    monkeypatch.setattr(observer.receipts, "reconstruct", lambda *_: report)
    before = observer.SLOTS["minus-1m"]
    result = observer.reconstruct(tmp_path, before, {})
    assert result["status"] == "pre_release_window_crossed"
    assert "levels" not in result
