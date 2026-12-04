import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_shared_xlf_quote as comparison  # noqa: E402
import observe_employment_entry_quotes as paired  # noqa: E402
import observe_xlf_equity_quotes as basket  # noqa: E402

SESSION = paired.RELEASE
CUTOFF = paired.cutoff_for(SESSION)
REQUESTED = CUTOFF - timedelta(seconds=2)
BOOK = {"t": "2026-12-04T14:59:57.000000000Z", "bp": 100, "ap": 101, "bs": 1, "as": 2}
TICK = timedelta(microseconds=1)


@pytest.fixture
def retain_quotes(tmp_path, monkeypatch):
    issuer_at = CUTOFF - timedelta(minutes=5)
    cohort = basket.IssuerCohort(
        f"{issuer_at:%Y%m%dT%H%M%S%fZ}",
        basket.preceding_session(SESSION),
        issuer_at,
        "synthetic-issuer-checksum",
        ("A", "XLF"),
    )
    monkeypatch.setattr(basket, "issuer_cohort", lambda _, **kwargs: cohort)

    def retain(source, row, received=CUTOFF, *, valid_checksum=True):
        body = json.dumps({"quotes": {"XLF": row}}).encode()
        digest = sha256(body).hexdigest() if valid_checksum else "damaged"
        if source is paired:
            provenance = {
                "parameters": paired.PARAMETERS,
                "request_started_at_utc": REQUESTED.isoformat(),
                "response_received_at_utc": received.isoformat(),
                "body_sha256": digest,
            }
        else:
            provenance = {
                "parameters": cohort.parameters,
                "issuer_attempt": cohort.attempt,
                "issuer_receipt_sha256": cohort.digest,
                "cutoff_utc": CUTOFF.isoformat(),
                "requested_at_utc": REQUESTED.isoformat(),
                "received_at_utc": received.isoformat(),
                "response_sha256": digest,
            }
        path = tmp_path / source.ARCHIVE / SESSION.isoformat() / "capture.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    **provenance,
                    "session_date_et": SESSION.isoformat(),
                    "endpoint": source.URL,
                    "http_status": 200,
                    "transport_error": None,
                    "body": base64.b64encode(body).decode(),
                }
            )
        )
        return sha256(path.read_bytes()).hexdigest()

    return retain


@pytest.mark.parametrize(
    ("changes", "time_match", "book_match", "difference_ns"),
    [
        ({}, True, True, 0),
        ({"t": "2026-12-04T14:59:57.000000001Z"}, False, True, 1),
        ({"bs": 5}, True, False, 0),
    ],
)
def test_verified_quote_pair_preserves_distinct_event_and_book_evidence(
    tmp_path, retain_quotes, changes, time_match, book_match, difference_ns
):
    paired_hash = retain_quotes(paired, BOOK, CUTOFF - TICK)
    basket_hash = retain_quotes(basket, {**BOOK, **changes})
    report = comparison.audit(tmp_path, CUTOFF)
    assert report["status"] == "compared"
    assert report["event_timestamps_match"] is time_match
    assert report["top_of_book_prices_and_sizes_match"] is book_match
    assert report["basket_minus_paired_event_ns"] == difference_ns
    assert report["basket_minus_paired_receipt_ms"] == 0.001
    assert report["inputs"]["paired_request"]["receipt_sha256"] == paired_hash
    assert report["inputs"]["basket_request"]["receipt_sha256"] == basket_hash
    assert report["inputs"]["basket_request"]["requested_at_utc"] == REQUESTED.isoformat()


def test_late_or_corrupt_body_cannot_become_a_comparable_quote(tmp_path, retain_quotes):
    retain_quotes(paired, BOOK)
    retain_quotes(basket, BOOK, CUTOFF + TICK)
    assert comparison.audit(tmp_path, CUTOFF - TICK)["status"] == "pending"
    original_cutoff = comparison.audit(tmp_path, CUTOFF)
    assert original_cutoff["inputs"]["basket_request"] == {"status": "not_observed"}
    later = comparison.audit(tmp_path, CUTOFF + TICK)
    assert later["status"] == "incomplete"
    assert later["inputs"]["basket_request"]["status"] == "response_after_cutoff"
    assert "event_at_utc" not in later["inputs"]["basket_request"]

    retain_quotes(basket, BOOK, CUTOFF + TICK, valid_checksum=False)
    assert comparison.audit(tmp_path, CUTOFF) == original_cutoff
    later_invalid = comparison.audit(tmp_path, CUTOFF + TICK)
    assert later_invalid["inputs"]["basket_request"]["status"] == "unverifiable"


def test_comparison_reports_basket_age_diagnostic_independently(tmp_path, retain_quotes):
    old = {**BOOK, "t": "2026-12-04T14:59:50.000000000Z"}
    retain_quotes(paired, old)
    retain_quotes(basket, old)
    report = comparison.audit(tmp_path, CUTOFF)
    assert report["status"] == "compared"
    assert report["inputs"]["basket_request"]["source_quote_status"] == "stale"
    assert report["inputs"]["paired_request"]["source_quote_status"] == "two_sided"
