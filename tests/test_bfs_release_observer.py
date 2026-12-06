import base64
import importlib
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_bfs_release")


PAGE = b"""
<h4>FOR IMMEDIATE RELEASE: Friday, December 11, 2026</h4>
<div class="documentnumber">CB26-999</div>
<span>Business Applications for November 2026, adjusted for seasonal variation, were
1,000, a decrease of 0.5 percent compared to October 2026.</span>
<a href="/econ/bfs/pdf/bfs_current.pdf">Business Formation Statistics Press Release</a>
"""
VALUES = {
    "release_number": "CB26-999",
    "seasonally_adjusted_us": {
        "total": {"current_count": 1000, "published_monthly_change_percent": "-0.5"}
    },
}


def test_bfs_html_corroborates_release_identity_count_and_signed_change(observer, monkeypatch):
    clock = observer.stamp("2026-12-11T15:00:00Z")
    month = observer.bfs.UPCOMING
    monkeypatch.setattr(observer.bfs, "parse_pdf", lambda *_: VALUES)
    assert observer.corroborate(PAGE, b"fixture", month, clock)["reference_month"] == "2026-11"
    for find, replace, reason in (
        (b"December 11", b"November 12", "confirm the expected release date"),
        (b"CB26-999", b"CB26-998", "release number"),
        (b"1,000", b"2,000", "application count"),
        (b"a decrease", b"an increase", "application change"),
    ):
        with pytest.raises(ValueError, match=reason):
            observer.corroborate(PAGE.replace(find, replace), b"fixture", month, clock)


def test_bfs_run_due_keeps_stale_editions_out_and_recovers_a_complete_capture(
    observer, tmp_path, monkeypatch
):
    publication = importlib.import_module("opening_receipt_publication")
    release = observer.stamp("2026-12-11T15:00:00Z")
    clock = release - timedelta(microseconds=1)
    binding, slots = observer.plan(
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
    monkeypatch.setattr(observer, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    requests = []
    pdf = b"stale"

    def parse_pdf(body, month, scheduled):
        assert month == observer.bfs.UPCOMING
        assert scheduled == release
        if body != b"fresh":
            raise ValueError("BFS printed release clock disagrees with the Census calendar")
        return VALUES

    def request(url, *, headers):
        nonlocal clock
        assert headers == {"Cache-Control": "no-cache"}
        requests.append(url)
        body = PAGE if url == observer.SOURCES["release-page"] else pdf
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

    monkeypatch.setattr(observer.bfs, "parse_pdf", parse_pdf)
    monkeypatch.setattr(observer, "request", request)
    folder = tmp_path.resolve() / "scheduled"
    assert observer.run_due(folder, binding, slots, clock) == []
    assert requests == [] and not folder.exists()

    clock = release
    assert observer.run_due(folder, binding, slots, clock) == ["scheduled-release"]
    stale = observer.readout(folder, binding, slots, clock)
    assert stale["attempts"]["scheduled-release"]["status"] == "unverified_edition"
    assert stale["first_verified"] is None

    def interrupted(*_):
        raise OSError("synthetic publication failure")

    clock = release + timedelta(minutes=1)
    pdf = b"fresh"
    with monkeypatch.context() as patch:
        patch.setattr(observer, "publish_timed_report", interrupted)
        with pytest.raises(OSError, match="synthetic publication failure"):
            observer.run_due(folder, binding, slots, clock)

    clock = release + timedelta(minutes=4)
    assert observer.run_due(folder, binding, slots, clock) == []
    result = observer.readout(folder, binding, slots, clock)
    assert requests == list(observer.SOURCES.values()) * 2
    assert result["first_verified"]["release_number"] == "CB26-999"
    assert result["first_verified"]["published_by_deadline"] is False
    assert result["first_verified"]["available_at_utc"] == clock.isoformat()
    assert (
        observer.readout(folder, binding, slots, clock - timedelta(microseconds=1))[
            "first_verified"
        ]
        is None
    )
