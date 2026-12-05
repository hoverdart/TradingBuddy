import csv
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path

import pytest

from tradingbuddy.research.registration import publish

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_cta_trade_revisions as revisions  # noqa: E402

SESSION = date(2026, 12, 4)
RECEIVED = datetime(2026, 12, 5, 2, 45, tzinfo=UTC)


def cxe_body(*, trailer="total 3"):
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Fri Dec 04 21:40:46 EDT 2026 prod"])
    writer.writerow([*revisions.REQUIRED_FIELDS, "parti lastHighLowInd"])
    for symbol, kind, action, sequence in [
        ("SPY", "FractionalTradeCancelError", "1", "100"),
        ("XLF", "FractionalTradeCancelError", "2", "101"),
        ("SPY", "FractionalTradeCorrection", "", "102"),
    ]:
        writer.writerow(
            [
                kind,
                symbol,
                "FINRA",
                "_16:15:06.466",
                "_12/04/2026 16:15:06",
                sequence,
                "0x1111111111111111",
                "0x2222222222222222",
                "T",
                "   I",
                "   I",
                action,
            ]
        )
    if trailer is not None:
        writer.writerow([trailer])
    return output.getvalue().encode()


def archive_attempt(root, body, *, received=RECEIVED, status=200, name="captured"):
    attempt = revisions.cxe_directory(root, SESSION) / name
    attempt.mkdir(parents=True)
    (attempt / "body").write_bytes(body)
    publish(
        attempt / "receipt.json",
        {
            "session_date_et": str(SESSION),
            "url": revisions.url_for(SESSION),
            "http_status": status,
            "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
            "received_at_utc": received.isoformat(),
            "body_bytes": len(body),
            "body_sha256": sha256(body).hexdigest(),
        },
    )
    return attempt


def test_cts_cxe_keeps_reporting_clocks_separate_from_receipt_availability(tmp_path):
    earlier = RECEIVED - timedelta(minutes=5)
    archive_attempt(tmp_path, b"unavailable", received=earlier, status=404, name="early")
    attempt = archive_attempt(tmp_path, cxe_body())
    pending = revisions.audit(tmp_path, SESSION, earlier - timedelta(microseconds=1))
    assert pending["status"] == "receipt_pending"
    before = revisions.audit(tmp_path, SESSION, RECEIVED - timedelta(microseconds=1))
    assert before["status"] == "http_unavailable" and before["http_status"] == 404
    assert "symbols" not in before

    report = revisions.audit(tmp_path, SESSION, RECEIVED, retain=True)
    assert report["archive_received_at_utc"] == RECEIVED.isoformat()
    assert report["revision_counts"] == {"cancel": 1, "correction": 1, "error": 1}
    assert [row["revision"] for row in report["symbols"]["SPY"]] == ["cancel", "correction"]
    (error,) = report["symbols"]["XLF"]
    assert error["revision"] == "error" and error["reported_transmission_time"] == "_16:15:06.466"
    assert "available_at" not in error
    assert (attempt / "audit.json").is_file()
    assert revisions.audit(tmp_path, SESSION, RECEIVED, retain=True) == report

    later = RECEIVED + timedelta(minutes=5)
    archive_attempt(tmp_path, b"unavailable again", received=later, status=404, name="later")
    assert revisions.audit(tmp_path, SESSION, later) == report

    (attempt / "body").write_bytes(b"changed")
    with pytest.raises(ValueError, match="body disagrees"):
        revisions.audit(tmp_path, SESSION, RECEIVED)


@pytest.mark.parametrize("trailer", ["total 4", None])
def test_cts_cxe_rejects_incomplete_revision_lists(trailer):
    with pytest.raises(ValueError, match="total disagrees|trailer is missing"):
        revisions.read_cxe(cxe_body(trailer=trailer), SESSION)
