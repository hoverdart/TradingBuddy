import json
import sys
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_spy_vix_candidate_inputs as candidate  # noqa: E402

DAY = date(2027, 1, 4)
CUTOFF = "2027-01-04T14:32:00+00:00"


def test_quote_guard_retains_a_stale_book_but_excludes_a_late_receipt(tmp_path, monkeypatch):
    manifest = json.dumps({"subscription": {"quotes": ["SPY", "XLF"]}}).encode()
    digest = sha256(manifest).hexdigest()
    as_of = candidate.cash.parse_time("2027-01-04T14:35:00Z")
    book = {
        "status": "two_sided_quote",
        "quote_event_at_utc": "2027-01-04T14:31:58+00:00",
        "first_receipt_at_utc": CUTOFF,
        "event_age_ns": 2_000_000_000,
    }
    durable = {"status": "verified", "boundary_utc": CUTOFF, "symbols": {"SPY": book.copy()}}

    def locate(root, day, checked_at, minutes):
        assert (root, day, checked_at, minutes) == (tmp_path, DAY, as_of, candidate.PROBE_MINUTES)
        return tmp_path / "capture", manifest, None

    def verify(*args, **kwargs):
        return {
            "manifest_sha256": digest,
            "quote_observations": {
                "status": "verified",
                "frames_sha256": "test-quote-frames",
                "cutoffs": [{"boundary_utc": CUTOFF, "symbols": {"SPY": book}}],
                "durable_cutoff": durable,
                "reader_cutoff": {**durable, "symbols": {"SPY": {"status": "no_visible_quote"}}},
            },
        }

    monkeypatch.setattr(candidate, "opening_capture", locate)
    monkeypatch.setattr(candidate, "verify_attempt", verify)
    row = candidate.quote_at_cutoff(tmp_path, DAY, as_of, CUTOFF)
    assert row["status"] == "observed"
    assert row["capture_manifest_sha256"] == digest
    assert row["quote_frames_sha256"] == "test-quote-frames"
    assert row["durable_cutoff"]["spy_quote"]["status"] == "observed"
    assert row["reader_cutoff"]["spy_quote"]["status"] == "no_visible_quote"

    book["quote_event_at_utc"] = "2027-01-04T14:31:57.999999999+00:00"
    book["event_age_ns"] += 1
    row = candidate.quote_at_cutoff(tmp_path, DAY, as_of, CUTOFF)
    assert row["status"] == "stale_quote"
    assert row["durable_cutoff"]["spy_quote"]["status"] == "observed"
    book["first_receipt_at_utc"] = "2027-01-04T14:32:00.000000001+00:00"
    with pytest.raises(ValueError, match="unavailable at the opening cutoff"):
        candidate.quote_at_cutoff(tmp_path, DAY, as_of, CUTOFF)


def test_join_keeps_broker_and_distribution_evidence_separate_from_observation_coverage():
    session = DAY.isoformat()
    prior_session = "2026-12-31"
    as_of = "2027-01-04T16:00:00+00:00"
    monthly = {
        "as_of_utc": as_of,
        "daily_openings": {
            session: {
                "cutoff_utc": CUTOFF,
                "previous_close": {"session_et": prior_session, "status": "unobserved_at_cutoff"},
                "effr": {"latest_observation": {"effective_date": "2026-12-30"}},
            }
        },
    }
    volatility = {
        "as_of_utc": as_of,
        "openings": {
            session: {
                "cutoff_utc": CUTOFF,
                "cutoff_elapsed": True,
                "required_prior_session_et": prior_session,
                "selected_close_by_cutoff": {"source_receipt_sha256": "first"},
            }
        },
    }
    distributions = {prior_session: {"issuer_response_status": "distribution_not_listed"}}
    quotes = {session: {"status": "observed"}}
    report = candidate.join_inputs(monthly, volatility, distributions, quotes)
    assert report["broker_cash_credits"] == "unobserved"
    assert report["december_distribution_cutoffs"] == distributions
    assert report["daily_openings"][session]["candidate_input_coverage"] == "observed"

    quotes[session]["status"] = "stale_quote"
    row = candidate.join_inputs(monthly, volatility, distributions, quotes)["daily_openings"]
    assert row[session]["candidate_input_coverage"] == "incomplete"
    volatility["openings"][session]["required_prior_session_et"] = "2026-12-30"
    with pytest.raises(ValueError, match="opening checks disagree"):
        candidate.join_inputs(monthly, volatility, distributions, quotes)
