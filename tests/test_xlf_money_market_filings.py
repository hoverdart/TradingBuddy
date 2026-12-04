import base64
import json
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_xlf_money_market_filings as filings  # noqa: E402


def submissions(rows):
    fields = ("form", "reportDate", "accessionNumber", "acceptanceDateTime", "filingDate")
    return json.dumps(
        {
            "cik": filings.CIK,
            "filings": {
                "recent": {
                    field: [row[index] for row in rows] for index, field in enumerate(fields)
                }
            },
        }
    ).encode()


def save(path, body, received, status=200):
    path.write_text(
        json.dumps(
            {
                "url": filings.SOURCE,
                "request_started_at_utc": (received - timedelta(milliseconds=10)).isoformat(),
                "response_received_at_utc": received.isoformat(),
                "http_status": status,
                "body_sha256": sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode(),
            }
        )
    )


def test_registrant_filings_leave_the_workbook_identifier_and_transaction_nav_unverified(tmp_path):
    path = tmp_path / "response.json"
    received = datetime(2026, 12, 7, 16, 30, tzinfo=UTC)
    october = ("N-MFP3", "2026-10-31", "0001410368-26-111008", "2026-11-06T17:00:00Z", "2026-11-06")
    november = (
        "N-MFP3",
        "2026-11-30",
        "0001410368-26-121008",
        "2026-12-07T16:00:00Z",
        "2026-12-07",
    )
    unrelated = (
        "N-CSR",
        "2026-11-30",
        "0001410368-26-131008",
        "2026-12-07T16:00:00Z",
        "2026-12-07",
    )

    save(path, submissions([october, unrelated]), received)
    report = filings.replay(path)
    assert report["periods"]["2026-11-30"] == {
        "status": "not_listed_in_recent_submissions",
        "filings": [],
    }

    save(path, submissions([november, october, unrelated]), received)
    report = filings.replay(path)
    assert report["periods"]["2026-11-30"]["status"] == "registrant_filings_listed"
    assert len(report["periods"]["2026-11-30"]["filings"]) == 1
    assert report["workbook_class_identifier_mapping"] == "unverified"
    assert report["point_in_time_transaction_nav"] == "unverified"

    save(path, submissions([november]), received - timedelta(hours=1))
    with pytest.raises(ValueError, match="Invalid or conflicting"):
        filings.replay(path)


def test_a_refused_request_supplies_no_filing_listing(tmp_path):
    path = tmp_path / "response.json"
    save(path, b"access refused", datetime(2026, 12, 7, 16, 30, tzinfo=UTC), status=403)
    report = filings.replay(path)
    assert report["http_status"] == 403
    assert report["periods"] is None
