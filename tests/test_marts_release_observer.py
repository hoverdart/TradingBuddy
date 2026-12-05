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
    return importlib.import_module("observe_marts_release")


def record(url, body, requested, received, status=200):
    return {
        "url": url,
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": status,
        "error": None,
        "body": base64.b64encode(body).decode("ascii"),
        "body_sha256": sha256(body).hexdigest(),
    }


def test_marts_replay_only_exposes_published_verified_edition(observer, monkeypatch, tmp_path):
    first, backup = observer.SLOTS.values()
    seconds = timedelta(seconds=1)
    clock = first
    calls = []

    def get(url, **kwargs):
        nonlocal clock
        requested = clock
        clock += seconds
        calls.append(url)
        return record(url, b"october" if requested < backup else b"november", requested, clock)

    def parse(page, pdf, month, release):
        assert month == observer.MONTH and release == observer.RELEASE
        if page != b"november" or pdf != b"november":
            raise ValueError("stale edition")
        return {"ex_auto_current_monthly_change_percent": "0.2"}

    publication = importlib.import_module("opening_receipt_publication")
    monkeypatch.setattr(observer, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock + seconds)
    monkeypatch.setattr(observer, "request", get)
    monkeypatch.setattr(observer, "parse_rolling_release", parse)

    root = tmp_path.resolve() / "pilot"
    assert not observer.run_due(root, first - seconds)
    assert not root.exists()
    assert observer.run_due(root, first)
    assert observer.run_due(root, first + seconds)
    assert len(calls) == 2
    assert observer.replay(root, clock)["attempts"]["plus-1m"]["status"] == "capture_in_progress"
    assert observer.replay(root, clock + seconds)["attempts"]["plus-1m"]["status"] == (
        "unverified_edition"
    )

    clock = backup
    assert observer.run_due(root, backup)
    assert calls == list(observer.SOURCES.values()) * 2
    report = observer.replay(root, clock + seconds)["attempts"]["plus-6m"]
    assert report["status"] == "verified"
    assert report["published_by_deadline"] is True
    assert report["available_at_utc"] == (clock + seconds).isoformat()
    assert report["ex_auto_current_monthly_change_percent"] == "0.2"

    path = observer.receipt_path(root / "plus-6m", "release-pdf")
    corrupted = json.loads(path.read_bytes())
    corrupted["body_sha256"] = "0" * 64
    path.write_text(json.dumps(corrupted))
    with pytest.raises(ValueError, match="checksum mismatch"):
        observer.replay(root, clock + seconds)


@pytest.mark.parametrize(
    ("last_minute", "expected"), [(1, "source_unavailable"), (3, "late_receipts")]
)
def test_marts_preserves_http_failures_and_late_receipts(observer, tmp_path, last_minute, expected):
    folder = tmp_path.resolve()
    start = observer.SLOTS["plus-1m"]
    for source, url in observer.SOURCES.items():
        received = start if source == "sales-page" else start + last_minute * observer.MINUTE
        status = 503 if source == "release-pdf" else 200
        observer.publish(
            observer.receipt_path(folder, source), record(url, b"body", start, received, status)
        )
    result = observer.reconstruct(
        folder, observer.MONTH, observer.RELEASE, start, start + 2 * observer.MINUTE
    )
    assert result["status"] == expected
    assert result["last_source_received_at_utc"] == received.isoformat()
    assert set(result["receipt_sha256"]) == set(observer.SOURCES)


def test_marts_late_recovery_preserves_actual_publication_clock(observer, monkeypatch, tmp_path):
    root = tmp_path.resolve()
    start = observer.SLOTS["plus-1m"]
    late = start + 3 * observer.MINUTE
    slot = root / "plus-1m"
    monkeypatch.setattr(observer, "request", lambda url, **_: record(url, b"edition", start, start))
    monkeypatch.setattr(observer, "parse_rolling_release", lambda *_: {})
    publication = importlib.import_module("opening_receipt_publication")
    monkeypatch.setattr(publication, "now_utc", lambda: late)

    observer.capture(slot, start)
    before = late - timedelta(seconds=1)
    assert observer.replay(root, before)["attempts"]["plus-1m"]["status"] == "capture_unpublished"
    observer.complete(slot, start, late)
    assert observer.replay(root, before)["attempts"]["plus-1m"]["status"] == "capture_unpublished"
    result = observer.replay(root, late)["attempts"]["plus-1m"]
    assert result["status"] == "verified"
    assert result["available_at_utc"] == late.isoformat()
    assert result["published_by_deadline"] is False
