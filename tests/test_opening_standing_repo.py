import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_opening_standing_repo as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402
from standing_repo_source import FULL_ALLOTMENT_START, MORNING_START, morning_results  # noqa: E402


def raw(*rows):
    return json.dumps({"repo": {"operations": rows}}).encode()


def result(day, *, accepted=0, **fields):
    capped = day < FULL_ALLOTMENT_START
    return {
        "operationId": f"repo-{day}",
        "operationDate": str(day),
        "auctionStatus": "Results",
        "operationType": "Repo",
        "operationMethod": "Multiple Price" if capped else "Full Allotment",
        **({"operationLimit": 500_000_000_000} if capped else {}),
        "releaseTime": "08:15",
        "closeTime": "08:30",
        "settlementDate": str(day),
        "maturityDate": str(day + timedelta(days=1)),
        "settlementType": "Same Day",
        "term": "Overnight",
        "note": "",
        "lastUpdated": f"{day} 08:31:00",
        "totalAmtAccepted": accepted,
        "totalAmtSubmitted": accepted,
        "details": [
            {"securityType": name, "amtAccepted": amount, "amtSubmitted": amount}
            for name, amount in (("Treasury", accepted), ("Agency", 0), ("Mortgage-Backed", 0))
        ],
        **fields,
    }


def test_morning_repo_checks_regime_and_ignores_exercises_and_afternoon():
    start = MORNING_START - timedelta(days=1)
    end = FULL_ALLOTMENT_START
    rows = raw(
        result(start),
        result(MORNING_START, releaseTime="08:14"),
        result(end, accepted=200),
        result(end, note="Small Value Exercise"),
        result(end, closeTime="13:45", releaseTime="13:30"),
    )
    parsed = morning_results(rows, start, end)
    assert parsed.keys() == {MORNING_START, end}
    assert parsed[MORNING_START]["operation_method"] == "Multiple Price"
    assert parsed[MORNING_START]["operation_open_et"] == "08:14"
    assert parsed[MORNING_START]["accepted_usd"] == 0
    assert parsed[MORNING_START]["archive_last_updated_at_utc_assuming_eastern"].endswith(
        "12:31:00+00:00"
    )
    assert parsed[end]["operation_method"] == "Full Allotment"
    assert parsed[end]["collateral"]["Treasury"]["accepted_usd"] == 200
    assert parsed[end]["archive_last_updated_at_utc_assuming_eastern"].endswith("13:31:00+00:00")


def test_morning_repo_rejects_duplicate_results_and_unreconciled_awards():
    day = FULL_ALLOTMENT_START
    with pytest.raises(ValueError, match="Duplicate morning"):
        morning_results(raw(result(day), result(day)), day, day)
    with pytest.raises(ValueError, match="award totals disagree"):
        morning_results(raw(result(day, accepted=10, totalAmtAccepted=100)), day, day)
    with pytest.raises(ValueError, match="timestamp precedes"):
        morning_results(raw(result(day, lastUpdated=f"{day} 08:29:59")), day, day)


@pytest.mark.parametrize(
    ("award", "publication_delay", "at_cutoff", "later_status"),
    [
        (None, 0, "missing_at_cutoff", "missing_at_cutoff"),
        (0, 0, "verified_by_cutoff", "verified_by_cutoff"),
        (0, 1, "missing_at_cutoff", "observed_late"),
    ],
)
def test_cutoff_uses_local_publication_and_keeps_zero_distinct_from_missing(
    tmp_path, monkeypatch, award, publication_delay, at_cutoff, later_status
):
    day = observer.OPENING
    cutoff = observer.cutoff_for(day)
    available = cutoff + timedelta(microseconds=publication_delay)
    raw_body = raw(result(day, accepted=award)) if award is not None else raw()
    response = {
        "url": observer.results_url(day),
        "http_status": 200,
        "error": None,
        "requested_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
        "received_at_utc": (cutoff - timedelta(seconds=1)).isoformat(),
        "body": base64.b64encode(raw_body).decode(),
        "body_sha256": sha256(raw_body).hexdigest(),
    }
    slot = "before_cutoff"
    path = observer.receipt_path(tmp_path, day, slot)
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(
        path, {"opening_session_et": day.isoformat(), "slot": slot, "response": response}
    )
    assert observer.audit(tmp_path, day, cutoff - timedelta(microseconds=1))["attempts"] == {}
    assert observer.audit(tmp_path, day, cutoff)["status"] == at_cutoff
    assert observer.audit(tmp_path, day, available)["status"] == later_status
