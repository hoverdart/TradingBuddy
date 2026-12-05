import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_opening_standing_repo as observer  # noqa: E402
import opening_context_receipts as context_receipts  # noqa: E402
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


def publish_attempt(root, monkeypatch, slot, body, available, *, requested=None):
    day = observer.OPENING
    response = {
        "url": observer.results_url(day),
        "http_status": 200,
        "error": None,
        "requested_at_utc": (requested or available - timedelta(seconds=2)).isoformat(),
        "received_at_utc": (available - timedelta(seconds=1)).isoformat(),
        "body": base64.b64encode(body).decode(),
        "body_sha256": sha256(body).hexdigest(),
    }
    path = observer.receipt_path(root, day, slot)
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(
        path, {"opening_session_et": day.isoformat(), "slot": slot, "response": response}
    )
    return path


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
    publish_attempt(
        tmp_path,
        monkeypatch,
        "before_cutoff",
        raw_body,
        available,
        requested=cutoff - timedelta(seconds=2),
    )
    assert observer.audit(tmp_path, day, cutoff - timedelta(microseconds=1))["attempts"] == {}
    assert observer.audit(tmp_path, day, cutoff)["status"] == at_cutoff
    replay = observer.audit(tmp_path, day, available)
    assert replay["status"] == later_status
    selected = replay["latest_verified_result_by_cutoff"]
    if later_status == "verified_by_cutoff":
        assert selected["operation"]["accepted_usd"] == 0
    else:
        assert selected is None


def test_opening_report_replays_the_latest_cutoff_version_after_a_late_revision(
    tmp_path, monkeypatch
):
    day = observer.OPENING
    cutoff = observer.cutoff_for(day)
    early = cutoff - timedelta(minutes=86)
    last = cutoff - timedelta(minutes=4)
    late = cutoff + timedelta(minutes=6)
    key = "nyfed_morning_standing_repo"
    before_scope = context_receipts.STANDING_REPO_SCHEDULE_START - timedelta(microseconds=1)
    assert key not in context_receipts.opening_context_status(tmp_path, day, before_scope)
    assert key not in context_receipts.opening_context_status(
        tmp_path, day + timedelta(days=1), cutoff
    )

    publish_attempt(
        tmp_path, monkeypatch, "after_operation_close", raw(result(day, accepted=100)), early
    )
    publish_attempt(tmp_path, monkeypatch, "before_cutoff", raw(result(day, accepted=200)), last)
    saved = tmp_path / "saved-report.json"
    saved.write_text(
        json.dumps(
            {
                "scope": "scheduled_opening_research_input_receipts",
                "checked_at_utc": cutoff.isoformat(),
                "available_at_utc": (cutoff + timedelta(microseconds=1)).isoformat(),
                "sessions": [
                    {
                        "session_date_et": day.isoformat(),
                        "opening_context": context_receipts.opening_context_status(
                            tmp_path, day, cutoff
                        ),
                    }
                ],
            }
        )
    )
    new_receipt = publish_attempt(
        tmp_path, monkeypatch, "after_cutoff", raw(result(day, accepted=300)), late
    )
    at_review = context_receipts.opening_context_status(tmp_path, day, late)[key]["evidence"]
    assert at_review["first_verified_result_at_utc"] == early.isoformat()
    assert at_review["latest_verified_result_by_cutoff"]["operation"]["accepted_usd"] == 200
    assert at_review["attempts"]["after_cutoff"]["operation"]["accepted_usd"] == 300
    replay = context_receipts.verify_saved_context(saved, tmp_path, late, (day,))
    assert replay["verified_context_status"][day.isoformat()][key] == "verified_by_cutoff"

    new_receipt.write_text("{}")
    assert (
        context_receipts.opening_context_status(tmp_path, day, late)[key]["status"] == "unverified"
    )
    assert context_receipts.verify_saved_context(saved, tmp_path, late, (day,)) == replay
