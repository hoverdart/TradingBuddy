import base64
import csv
import importlib
import json
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path

import pytest

from tradingbuddy.research.registration import publish


def test_storage_receipts_keep_reclassification_and_observed_clock_separate(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    audit = importlib.import_module("audit_eia_natural_gas_storage")
    release, week = date(2026, 12, 3), date(2026, 11, 27)
    label = datetime(2026, 12, 3, 15, 30, tzinfo=UTC)
    receipt = label + timedelta(seconds=4)
    buffer = StringIO()
    csv.writer(buffer).writerows(
        [
            ["Energy Information Administration"],
            ["Working Gas in Underground Storage, Lower 48"],
            [
                "Released: December 3, 2026 at 10:30 a.m. (eastern time) "
                "for the Week Ending November 27, 2026"
            ],
            ["Next Release: December 10, 2026"],
            ["Region", "Stocks in billion (Bcf)"],
            [],
            [
                "",
                "27-Nov-26",
                "",
                "",
                "20-Nov-26",
                "",
                "",
                "net change (Bcf)",
                "",
                "",
                "implied flow (Bcf)",
            ],
            ["Total", "1,005", "", "", "1,000", "", "", "5", "", "", "-3"],
        ]
    )
    doc = {
        "release_name": "Weekly Natural Gas Storage Report",
        "release_date": "2026-Dec-03 00:00:00",
        "current_week": str(week),
        "week_ago": "2026-11-20",
        "series": [
            {
                "series_id": audit.SERIES,
                "units": "billion cubic feet",
                "name": "total lower 48 states",
                "data": [[str(week), 1005], ["2026-11-20", 1000]],
                "calculated": {
                    "net_change": 5,
                    "implied_flow": -3,
                    "revision_flag_net_change": "false",
                    "reclassification_flag_net_change": "true",
                    "revision_flag_implied_flow": "false",
                    "reclassification_flag_implied_flow": "false",
                },
            }
        ],
    }

    def save(folder, name, body, received):
        publish(
            folder / f"{name}.receipt.json",
            {
                "url": audit.endpoint(name, product=audit.PRODUCT),
                "redirect_endpoint": audit.redirect_endpoint(name, product=audit.PRODUCT),
                "received_at_utc": received.isoformat(),
                "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
                "http_status": 200,
                "error": None,
                "headers": {"Last-Modified": "Thu, 03 Dec 2026 14:36:43 GMT"},
                "body_sha256": sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode("ascii"),
            },
        )

    csv_body = buffer.getvalue().encode()
    save(tmp_path, "wngsr.csv", csv_body, receipt - timedelta(seconds=2))
    save(tmp_path, "wngsr.json", json.dumps(doc).encode(), receipt)
    before = audit.audit(tmp_path, release, week, as_of=receipt - timedelta(microseconds=1))
    assert before["status"] == "receipts_pending_at_cutoff"
    assert "published_implied_flow_bcf" not in before
    result = audit.audit(tmp_path, release, week, as_of=receipt)
    assert result["publisher_actual_publication_at_utc"] is None
    assert result["publisher_label_at_utc"] == label.isoformat()
    assert result["sources_complete_at_utc"] == receipt.isoformat()
    assert result["published_implied_flow_bcf"] == -3
    assert result["published_net_change_bcf"] == 5
    assert result["flags"]["reclassification_flag_net_change"]
    with pytest.raises(ValueError, match="different edition"):
        audit.audit(tmp_path, release + timedelta(days=7), week, as_of=receipt)

    wrong = tmp_path / "mismatch"
    save(wrong, "wngsr.csv", csv_body, receipt - timedelta(seconds=2))
    doc["series"][0]["calculated"]["implied_flow"] = 5
    save(wrong, "wngsr.json", json.dumps(doc).encode(), receipt)
    with pytest.raises(ValueError, match="CSV and JSON disagree"):
        audit.audit(wrong, release, week, as_of=receipt)
