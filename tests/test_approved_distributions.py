import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from tradingbuddy.data.alpaca import Page

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import audit_approved_distributions as audit  # noqa: E402
from audit_sector_distributions import SOURCE, issuer_request  # noqa: E402
from check_sector_data_pilot import archived_response_bytes  # noqa: E402


def test_approved_cash_distribution_uses_terminal_receipt_and_three_exact_terms(tmp_path):
    end = datetime(2026, 12, 5, 2, tzinfo=UTC)
    start_day, end_day = date(2024, 9, 30), date(2026, 5, 29)
    case = {
        "symbol": "XLF",
        "cusip": "81369Y605",
        "ex_date": "2026-03-23",
        "payable_date": "2026-03-25",
        "process_date": "2026-03-25",
        "record_date": "2026-03-23",
        "rate": 0.251492,
    }

    class History:
        def pages(self, kind, parameters):
            earlier = {
                **case,
                "ex_date": "2024-09-20",
                "process_date": "2024-10-31",
                "rate": "excluded",
            }
            first = {"corporate_actions": {"cash_dividends": [earlier]}, "next_page_token": "last"}
            last = {"corporate_actions": {"cash_dividends": [case]}, "next_page_token": None}
            yield Page(
                json.dumps(first).encode(),
                first,
                parameters,
                (end - timedelta(seconds=1)).isoformat(),
            )
            yield Page(
                json.dumps(last).encode(),
                last,
                {**parameters, "page_token": "last"},
                end.isoformat(),
            )

    archive = tmp_path / audit.ARCHIVE
    archived_response_bytes(
        archive / "vendor.json", audit.KIND, audit.vendor_request(start_day, end_day), History()
    )
    for symbol in audit.FUNDS:
        excluded = {"exDate": "09/20/2024", "dividend": "excluded"}
        row = {
            "exDate": "03/23/2026",
            "recordDate": "03/23/2026",
            "payableDate": "03/25/2026",
            "dividend": "0.251492",
            "shortTeamCapital": "-",
            "longTeamCapital": "-",
        }
        body = json.dumps([excluded, row] if symbol == "XLF" else [excluded]).encode()
        path = archive / "issuer" / f"{symbol}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "url": SOURCE,
                    "request": issuer_request(symbol),
                    "retrieved_at_utc": (end - timedelta(seconds=2)).isoformat(),
                    "sha256": sha256(body).hexdigest(),
                    "body": base64.b64encode(body).decode(),
                }
            )
        )

    assert audit.audit(tmp_path, REPO / "configs", as_of=end - timedelta(microseconds=1)) == {
        "status": "archive_not_yet_received"
    }
    report = audit.audit(tmp_path, REPO / "configs", as_of=end)
    assert report["available_at_utc"] == end.isoformat()
    assert report["original_publication_times"] == "unobserved"
    assert report["vendor"]["record_counts"]["cash_dividends_outside_ex_date_scope"] == 1
    assert report["splits"]["exploration"]["funds"]["XLF"]["matched_ex_dates"] == []
    (matched,) = report["splits"]["validation"]["funds"]["XLF"]["matched_ex_dates"]
    assert matched["same_terms"] is True
    assert matched["vendor"]["calendar_days_from_ex_date_to_process"] == 2
    assert matched["vendor"]["process_date"] == matched["issuer"]["payable_date"]
