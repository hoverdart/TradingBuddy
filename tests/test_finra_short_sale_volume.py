import base64
import json
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_finra_short_sale_volume as audit  # noqa: E402


def body(*rows):
    return "\r\n".join((audit.HEADER, *rows, str(len(rows)), "")).encode()


def test_finra_fractional_counts_reconcile_with_the_inclusive_short_total():
    _, consolidated = audit.parse_daily_file(
        body("20261204|XLF|3.000001|0.500001|7.000001|Q,N"), audit.LAST, "CNMS"
    )
    _, nasdaq = audit.parse_daily_file(
        body("20261204|XLF|2.000001|0.500001|5.000001|Q"), audit.LAST, "FNSQ"
    )
    _, nyse = audit.parse_daily_file(body("20261204|XLF|1|0|2|N"), audit.LAST, "FNYX")
    assert audit.parse_daily_file(body(), audit.LAST, "FNRA") == (0, {})
    assert consolidated["XLF"].shares[0] == Decimal("3.000001")
    assert audit.reconcile_symbol("XLF", consolidated, {"FNSQ": nasdaq, "FNYX": nyse}) == {
        "status": "agrees",
        "reporting_facilities": ["N", "Q"],
        "matching_share_fields": list(audit.FIELDS),
    }
    assert audit.reconcile_symbol("SPY", consolidated, {}) == {
        "status": "missing_consolidated_symbol"
    }
    assert audit.reconcile_symbol("XLF", consolidated, {"FNSQ": nasdaq}) == {
        "status": "reporting_facilities_disagree"
    }


@pytest.mark.parametrize(
    ("records", "reason"),
    [
        (("20261203|XLF|1|0|2|Q",), "trade date"),
        (("20261204|XLF|1|0|2|Q",) * 2, "duplicate symbol"),
        (("20261204|XLF|1|0|2|O",), "reporting facility"),
        (("20261204|XLF|1.0000001|0|2|Q",), "share quantity"),
        (("20261204|XLF|1|2|3|Q",), "inclusive total"),
    ],
)
def test_finra_rows_reject_wrong_dates_duplicates_and_invalid_counts(records, reason):
    with pytest.raises(ValueError, match=reason):
        audit.parse_daily_file(body(*records), audit.LAST, "CNMS")


def test_finra_archive_withholds_later_retrieval_and_rejects_a_truncated_file(tmp_path):
    path = tmp_path / "source.json"
    raw = body("20261204|XLF|1|0|2|Q").replace(b"\r\n1\r\n", b"\r\n2\r\n")
    received = datetime(2026, 12, 5, tzinfo=UTC)
    receipt = {
        "url": audit.BASE_URL + audit.file_name(audit.LAST, "CNMS"),
        "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": 200,
        "error": None,
        "body": base64.b64encode(raw).decode(),
        "body_sha256": sha256(raw).hexdigest(),
    }
    path.write_text(json.dumps(receipt))
    assert audit.audit_file(path, audit.LAST, "CNMS", received - timedelta(microseconds=1)) == (
        {"status": "not_yet_received"},
        {},
    )
    with pytest.raises(ValueError, match="trailer"):
        audit.audit_file(path, audit.LAST, "CNMS", received)
