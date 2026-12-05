import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_opening_dealer_fails as observer  # noqa: E402
import opening_context_receipts as context  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402

REFERENCE = observer.REFERENCES[observer.OPENING]


def response(url, day, received, change="-1"):
    rows = [
        {"asofdate": day.isoformat(), "keyid": series, "value": value}
        for series, value in zip(observer.SERIES.values(), ("10", "12", change, "2"), strict=True)
    ]
    raw = json.dumps({"pd": {"timeseries": rows}}).encode()
    return {
        "url": url,
        "http_status": 200,
        "error": None,
        "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
        "received_at_utc": received.isoformat(),
        "body": base64.b64encode(raw).decode(),
        "body_sha256": sha256(raw).hexdigest(),
    }


def test_exports_require_the_same_expected_week_and_published_changes():
    arrived = observer.nominal_release(REFERENCE)
    urls = observer.urls(REFERENCE)
    records = {
        "latest_export": response(urls["latest_export"], REFERENCE - timedelta(days=7), arrived),
        "dated_export": response(urls["dated_export"], REFERENCE, arrived),
    }
    stale = observer.inspect_exports(records, REFERENCE, arrived)
    assert stale["exports"]["latest_export"]["status"] == "expected_week_unverified"
    assert not stale["publisher_export_values_agree"]
    records["latest_export"] = response(urls["latest_export"], REFERENCE, arrived, "-2")
    mismatch = observer.inspect_exports(records, REFERENCE, arrived)
    assert all(row["status"] == "verified" for row in mismatch["exports"].values())
    assert not mismatch["publisher_export_values_agree"]
    with pytest.raises(ValueError, match="after its publication"):
        observer.inspect_exports(records, REFERENCE, arrived - timedelta(microseconds=1))


@pytest.mark.parametrize("delay_us", [0, 1])
def test_opening_replays_disk_availability_against_the_cutoff(tmp_path, monkeypatch, delay_us):
    day = observer.OPENING
    cutoff = observer.cutoff_for(day)
    received = cutoff - timedelta(seconds=2)
    available = cutoff + timedelta(microseconds=delay_us)
    slot = "before_cutoff"
    path = tmp_path / observer.ARCHIVE / day.isoformat() / f"{slot}.json"
    responses = {
        role: response(url, REFERENCE, received) for role, url in observer.urls(REFERENCE).items()
    }
    attempt = {"opening_session_et": day.isoformat(), "slot": slot, "responses": responses}
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(path, attempt)
    before = available - timedelta(microseconds=1)
    assert observer.audit(tmp_path, day, before)["attempts"] == {}
    candidate = context.opening_context_status(tmp_path, day, available)[
        "treasury_settlement_fails"
    ]
    assert candidate["status"] == ("observed_late" if delay_us else "verified_by_cutoff")
    assert candidate["pair_available_at_utc"] == available.isoformat()
    path.write_text("{}")
    assert observer.audit(tmp_path, day, before)["attempts"] == {}
    with pytest.raises(ValueError, match="checksum mismatch"):
        observer.audit(tmp_path, day, available)


def test_new_candidate_scope_preserves_retained_reports(tmp_path):
    before = context.DEALER_FAILS_SCHEDULE_START - timedelta(microseconds=1)
    assert "treasury_settlement_fails" not in context.opening_context_status(
        tmp_path, observer.OPENING, before
    )
    active = context.opening_context_status(
        tmp_path, observer.OPENING, before + timedelta(microseconds=1)
    )
    assert active["treasury_settlement_fails"]["status"] == "pending"
    assert "joint_cutoff_coverage" not in active
