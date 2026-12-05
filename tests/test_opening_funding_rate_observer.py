import base64
import json
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_opening_funding_rates as observer  # noqa: E402


def clock(hour, minute):
    return datetime(2026, 12, 7, hour, minute, tzinfo=UTC)


def capture(monkeypatch, folder, slot, requested, committed, *, sofr, effr, pilot=observer.DEFAULT):
    def receipt(url):
        name, dates = ("SOFR", sofr) if url == pilot.urls["SOFR"] else ("EFFR", effr)
        body = json.dumps(
            {
                "refRates": [
                    {
                        "effectiveDate": f"2026-12-{day:02}",
                        "type": name,
                        "percentRate": "1.0",
                        "revisionIndicator": "",
                    }
                    for day in (dates or ())
                ]
            }
        ).encode()
        return {
            "url": url,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": (committed - timedelta(microseconds=1)).isoformat(),
            "http_status": 200 if dates is not None else 503,
            "error": None,
            "body": base64.b64encode(body).decode(),
            "body_sha256": sha256(body).hexdigest(),
        }

    monkeypatch.setattr(observer, "request", receipt)
    monkeypatch.setattr(observer, "now_utc", lambda: committed)
    observer.capture(folder, slot, pilot)


def test_opening_requires_latest_effective_dates_to_match(monkeypatch, tmp_path):
    capture(monkeypatch, tmp_path, "early", clock(14, 40), clock(14, 41), sofr=[3], effr=[3])
    early = observer.audit(tmp_path, clock(14, 45))
    assert early["matching_effective_date_by_cutoff"] == "2026-12-03"
    assert not early["expected_pair_visible_by_cutoff"]

    capture(
        monkeypatch, tmp_path, "near_cutoff", clock(14, 57), clock(14, 58), sofr=[4, 3], effr=[3]
    )
    mismatched = observer.audit(tmp_path, observer.DEFAULT.cutoff)
    assert mismatched["matching_effective_date_by_cutoff"] is None
    assert mismatched["sources_visible_by_cutoff"]["SOFR"]["effective_date"] == "2026-12-04"

    capture(monkeypatch, tmp_path, "review", clock(15, 8), clock(15, 9), sofr=None, effr=[4])
    reviewed = observer.audit(tmp_path, clock(15, 10))
    assert reviewed["first_late_pair_at_utc"] == clock(15, 9).isoformat()
    assert reviewed["failed_sources_by_slot"] == {"review": {"SOFR": "HTTP 503"}}
    assert not reviewed["expected_pair_visible_by_cutoff"]
    assert reviewed["sources_visible_by_cutoff"] == mismatched["sources_visible_by_cutoff"]


@pytest.mark.parametrize("commit_delay_us", (0, 1))
def test_cutoff_uses_the_archive_clock_including_equality(monkeypatch, tmp_path, commit_delay_us):
    committed = observer.DEFAULT.cutoff + timedelta(microseconds=commit_delay_us)
    capture(monkeypatch, tmp_path, "near_cutoff", clock(14, 59), committed, sofr=[4], effr=[4])
    assert observer.audit(tmp_path, clock(14, 59))["slots_visible"] == []
    result = observer.audit(tmp_path, clock(15, 1))
    if commit_delay_us:
        assert not result["expected_pair_visible_by_cutoff"]
        assert result["first_late_pair_at_utc"] == committed.isoformat()
    else:
        assert result["expected_pair_visible_by_cutoff"]
        assert result["expected_pair_available_at_utc"] == committed.isoformat()
        assert result["first_late_pair_at_utc"] is None


def test_valid_empty_response_clears_an_older_snapshot(monkeypatch, tmp_path):
    capture(monkeypatch, tmp_path, "early", clock(14, 40), clock(14, 41), sofr=[4], effr=[4])
    capture(monkeypatch, tmp_path, "near_cutoff", clock(14, 57), clock(14, 58), sofr=[], effr=None)
    result = observer.audit(tmp_path, observer.DEFAULT.cutoff)
    assert not result["expected_pair_visible_by_cutoff"]
    assert result["first_timely_pair_at_utc"] == clock(14, 41).isoformat()
    assert result["sources_visible_by_cutoff"]["SOFR"]["effective_date"] is None
    assert result["sources_visible_by_cutoff"]["EFFR"]["effective_date"] == "2026-12-04"
    assert result["failed_sources_by_slot"] == {"near_cutoff": {"EFFR": "HTTP 503"}}


def test_repeated_capture_preserves_the_first_timely_pair(monkeypatch, tmp_path):
    capture(monkeypatch, tmp_path, "early", clock(14, 40), clock(14, 41), sofr=[4], effr=[4])
    capture(monkeypatch, tmp_path, "near_cutoff", clock(14, 57), clock(14, 58), sofr=[4], effr=[4])
    result = observer.audit(tmp_path, observer.DEFAULT.cutoff)
    assert result["first_timely_pair_at_utc"] == clock(14, 41).isoformat()
    assert result["expected_pair_available_at_utc"] == clock(14, 58).isoformat()


def test_uncommitted_bytes_stay_hidden_and_modified_bytes_fail(monkeypatch, tmp_path):
    capture(monkeypatch, tmp_path, "early", clock(14, 40), clock(14, 41), sofr=[4], effr=[4])
    marker = observer.marker_path(tmp_path, "early")
    contents = marker.read_bytes()
    marker.unlink()
    assert observer.audit(tmp_path, observer.DEFAULT.cutoff)["slots_visible"] == []
    marker.write_bytes(contents)
    raw = observer.raw_path(tmp_path, json.loads(contents)["attempt_id"])
    raw.write_bytes(raw.read_bytes() + b" ")
    with pytest.raises(ValueError, match="archive checksum mismatch"):
        observer.audit(tmp_path, observer.DEFAULT.cutoff)


def test_scheduler_is_bounded_and_review_reuses_a_timely_pair(monkeypatch, tmp_path):
    capture(monkeypatch, tmp_path, "early", clock(14, 40), clock(14, 41), sofr=[4], effr=[4])
    now = clock(15, 8)
    monkeypatch.setattr(observer, "now_utc", lambda: now)
    assert observer.due_slot(clock(14, 39)) is None
    assert observer.due_slot(clock(14, 57)) == "near_cutoff"
    assert observer.due_slot(observer.DEFAULT.cutoff) is None
    assert observer.due_slot(clock(15, 18)) is None
    assert observer.run_due(tmp_path, now.replace(year=2027))["status"] == "outside_pilot_window"
    review = observer.run_due(tmp_path, now)
    assert review["slot"] == "review"
    assert not review["capture_attempted"]
    assert review["opening_audit"]["expected_pair_visible_by_cutoff"]


def test_joint_pilot_audits_its_own_rates_and_rejects_the_other_session(monkeypatch, tmp_path):
    pilot = observer.JOINT
    asserted_cutoff = clock(15, 0).replace(day=9)
    request_at = asserted_cutoff - timedelta(minutes=3)
    available = asserted_cutoff - timedelta(minutes=2)
    assert pilot.cutoff == asserted_cutoff
    assert pilot.archive.parent == observer.DEFAULT.archive.parent
    assert pilot.archive != observer.DEFAULT.archive
    assert observer.due_slot(request_at) is None
    assert observer.due_slot(request_at, pilot) == "near_cutoff"
    assert all("endDate=2026-12-08" in url for url in pilot.urls.values())

    capture(
        monkeypatch,
        tmp_path,
        "near_cutoff",
        request_at,
        available,
        sofr=[8],
        effr=[8],
        pilot=pilot,
    )
    before = observer.audit(tmp_path, available - timedelta(microseconds=1), pilot)
    assert not before["expected_pair_visible_by_cutoff"]
    at_cutoff = observer.audit(tmp_path, asserted_cutoff, pilot)
    assert at_cutoff["expected_pair_available_at_utc"] == available.isoformat()
    assert at_cutoff["matching_effective_date_by_cutoff"] == "2026-12-08"
    with pytest.raises(ValueError, match="wrong session"):
        observer.audit(tmp_path, asserted_cutoff)
