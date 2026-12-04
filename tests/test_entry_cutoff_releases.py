import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_entry_cutoff_releases as observer  # noqa: E402

MICHIGAN = "michigan_consumer_sentiment"
FED = "new_york_fed_supply_chain_pressure"
MARK = observer.MARK
SECOND = timedelta(seconds=1)
OLD_MICHIGAN = b"<h1>Final Results for November 2026</h1><td>Index of Consumer Sentiment</td>"
TARGET_MICHIGAN = OLD_MICHIGAN.replace(b"Final", b"Preliminary").replace(b"November", b"December")
TARGET_FED = b"Date,46327,46357\n31-Oct-2026,1,2\n30-Nov-2026,,3\n"


def response(url, requested, received, body, *, status=200, error=None):
    return {
        "url": url,
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": status,
        "error": error,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }


def retain(root, source, record):
    requested = observer.stamp(record["requested_at_utc"])
    directory = root / source
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{requested:{observer.ATTEMPT_FORMAT}}.json"
    path.write_text(json.dumps(record))
    return path


def test_source_parsers_require_a_single_result_and_a_finite_current_vintage():
    assert observer.michigan_issue(TARGET_MICHIGAN) == {
        "reference_month": "2026-12-01",
        "stage": "preliminary",
    }
    with pytest.raises(ValueError, match="one survey issue"):
        observer.michigan_issue(OLD_MICHIGAN + TARGET_MICHIGAN)
    with pytest.raises(ValueError, match="table is absent"):
        observer.michigan_issue(b"<h1>Preliminary Results for December 2026</h1>")
    assert observer.supply_chain_issue(TARGET_FED) == {
        "reference_month": "2026-11-01",
        "vintage_label": "2026-12-01",
    }
    with pytest.raises(ValueError, match="month starts"):
        observer.supply_chain_issue(TARGET_FED.replace(b"46357", b"46327"))
    with pytest.raises(ValueError, match="current vintage observation"):
        observer.supply_chain_issue(TARGET_FED.replace(b",,3", b",,nan"))
    with pytest.raises(ValueError, match="increasing month ends"):
        observer.supply_chain_issue(TARGET_FED.replace(b"30-Nov-2026", b"29-Nov-2026"))


def test_receipt_clock_and_source_failures_are_independent(tmp_path):
    retain(
        tmp_path,
        MICHIGAN,
        response(observer.MICHIGAN, MARK - 3 * SECOND, MARK - 2 * SECOND, OLD_MICHIGAN),
    )
    retain(
        tmp_path,
        MICHIGAN,
        response(observer.MICHIGAN, MARK - SECOND, MARK + SECOND, TARGET_MICHIGAN),
    )
    retain(
        tmp_path,
        FED,
        response(observer.NEW_YORK_FED, MARK - SECOND, MARK, b"outage", status=503),
    )
    retain(
        tmp_path,
        FED,
        response(observer.NEW_YORK_FED, MARK + SECOND, MARK + 2 * SECOND, TARGET_FED),
    )
    at_cutoff = observer.audit(tmp_path, MARK)["sources"]
    assert at_cutoff[MICHIGAN]["first_target_observation"] is None
    assert [item["status"] for item in at_cutoff[MICHIGAN]["observations"]] == ["previous_issue"]
    assert at_cutoff[FED]["first_target_observation"] is None
    assert at_cutoff[FED]["observations"][0]["http_status"] == 503
    after = observer.audit(tmp_path, MARK + 2 * SECOND)["sources"]
    assert (
        after[MICHIGAN]["first_target_observation"]["received_at_utc"]
        == (MARK + SECOND).isoformat()
    )
    assert (
        after[FED]["first_target_observation"]["received_at_utc"] == (MARK + 2 * SECOND).isoformat()
    )


def test_pre_schedule_target_and_damaged_later_receipt(tmp_path):
    source = observer.NEW_YORK_FED
    early = response(source, MARK - 2 * SECOND, MARK - SECOND, TARGET_FED)
    retain(tmp_path, FED, early)
    late = response(source, MARK, MARK + SECOND, TARGET_FED)
    late["body_sha256"] = "wrong"
    retain(tmp_path, FED, late)

    as_of = observer.audit_source(tmp_path, FED, MARK)
    assert as_of["observations"][0]["status"] == "target_before_schedule"
    assert as_of["first_target_observation"] is None
    assert as_of["invalid_attempts"] == []
    later = observer.audit_source(tmp_path, FED, MARK + SECOND)
    assert later["first_target_observation"] is None
    assert "checksum mismatch" in later["invalid_attempts"][0]["reason"]


def test_capture_keeps_the_exact_source_response_and_hash(tmp_path, monkeypatch):
    original = response(observer.MICHIGAN, MARK, MARK + SECOND, TARGET_MICHIGAN)
    monkeypatch.setattr(observer, "request", {observer.MICHIGAN: original}.__getitem__)
    existing = observer.capture(tmp_path, MICHIGAN)
    assert json.loads(existing.read_bytes()) == original
    assert observer.capture(tmp_path, MICHIGAN) == existing
    observation = observer.replay(existing, MICHIGAN, MARK + SECOND)
    assert observation["receipt_sha256"] == sha256(existing.read_bytes()).hexdigest()
