import base64
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

from tradingbuddy.research.registration import publish

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_spy_vix as observer  # noqa: E402

HEADER = "DATE,OPEN,HIGH,LOW,CLOSE\n"
PREVIOUS = "12/03/2026,16.2,18.8,16.01,17.66\n"
TARGET = "12/04/2026,17.5,19.8,17.32,18.30\n"
REVISION = "12/04/2026,17.5,19.8,17.32,18.34\n"


def save_receipt(folder, requested, received, rows, *, corrupt=False):
    source = (HEADER + rows).encode()
    path = folder / f"{observer.stamp(requested):%Y%m%dT%H%M%S%fZ}-fixture.json"
    publish(
        path,
        {
            "url": observer.CBOE,
            "requested_at_utc": requested,
            "received_at_utc": received,
            "http_status": 200,
            "error": None,
            "headers": {},
            "body": base64.b64encode(source).decode(),
            "body_sha256": "damaged" if corrupt else sha256(source).hexdigest(),
        },
    )
    return sha256(path.read_bytes()).hexdigest()


def test_vix_audit_keeps_the_exact_prior_close_and_its_first_eligible_version(tmp_path):
    save_receipt(tmp_path, "2026-12-04T21:14:59.999999Z", "2026-12-04T21:15:01Z", PREVIOUS + TARGET)
    save_receipt(tmp_path, "2026-12-04T21:16:00Z", "2026-12-04T21:16:01Z", PREVIOUS)
    latest_at = observer.stamp("2026-12-07T14:32:00Z")
    first_hash = save_receipt(
        tmp_path, "2026-12-05T14:00:00Z", "2026-12-05T14:00:01Z", PREVIOUS + TARGET
    )
    repeated_hash = save_receipt(
        tmp_path, "2026-12-07T14:31:59Z", "2026-12-07T14:32:00Z", PREVIOUS + TARGET
    )
    save_receipt(
        tmp_path, "2026-12-07T14:32:00Z", "2026-12-07T14:32:00.000001Z", PREVIOUS + REVISION
    )

    earlier = observer.audit(tmp_path, observer.stamp("2026-12-05T14:00:00.999999Z"))
    pending = earlier["openings"]["2026-12-07"]
    assert pending["required_prior_session_et"] == "2026-12-04"
    assert not pending["cutoff_elapsed"]
    assert pending["selected_close_by_cutoff"] is None
    assert not pending["latest_eligible_response_by_cutoff"]["has_required_close"]
    assert earlier["openings"]["2026-12-04"]["latest_eligible_response_by_cutoff"] is None

    report = observer.audit(tmp_path, latest_at)
    opening = report["openings"]["2026-12-07"]
    assert opening["cutoff_elapsed"]
    assert opening["selected_close_by_cutoff"]["vix_close"] == "18.30"
    assert opening["selected_close_by_cutoff"]["source_receipt_sha256"] == first_hash
    assert opening["latest_eligible_response_by_cutoff"]["source_receipt_sha256"] == repeated_hash
    later = observer.audit(tmp_path, latest_at + timedelta(microseconds=1))
    assert later["successful_responses"] == report["successful_responses"] + 1
    assert later["openings"]["2026-12-07"] == opening


def test_vix_audit_withholds_a_required_close_after_verified_omission(tmp_path):
    save_receipt(tmp_path, "2026-12-05T13:00:00Z", "2026-12-05T13:00:01Z", PREVIOUS + TARGET)
    omission = save_receipt(tmp_path, "2026-12-05T14:00:00Z", "2026-12-05T14:00:01Z", PREVIOUS)
    bad = save_receipt(
        tmp_path,
        "2026-12-07T14:31:59Z",
        "2026-12-07T14:32:00Z",
        PREVIOUS + TARGET,
        corrupt=True,
    )
    report = observer.audit(tmp_path, observer.stamp("2026-12-07T14:32:00Z"))
    opening = report["openings"]["2026-12-07"]
    assert opening["selected_close_by_cutoff"] is None
    assert opening["latest_eligible_response_by_cutoff"]["source_receipt_sha256"] == omission
    assert not opening["latest_eligible_response_by_cutoff"]["has_required_close"]
    assert report["failed_responses"][0]["source_receipt_sha256"] == bad
