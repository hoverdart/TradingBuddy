"""Track public EDGAR filing receipts for the trust behind the candidate XLF cash holding."""

import argparse
import base64
import json
import re
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

import requests
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-money-market-filings-v1")
CIK = "0001107414"
SOURCE = f"https://data.sec.gov/submissions/CIK{CIK}.json"
PERIODS = ("2026-10-31", "2026-11-30")
ATTEMPT = re.compile(r"\d{8}T\d{12}Z")
ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
FORMS = {"N-MFP3", "N-MFP3/A"}
UNREADABLE = (OSError, ValueError, TypeError, KeyError, requests.RequestException)


def lookup_periods(body, received):
    payload = json.loads(body)
    if int(payload["cik"]) != int(CIK):
        raise ValueError("EDGAR response belongs to an unexpected registrant")
    recent = payload["filings"]["recent"]
    fields = ("form", "reportDate", "accessionNumber", "acceptanceDateTime", "filingDate")
    rows = {period: [] for period in PERIODS}
    seen = set()
    for form, period, accession, acceptance, filed in zip(
        *(recent[field] for field in fields), strict=True
    ):
        if form not in FORMS or period not in rows:
            continue
        accepted = utc(datetime.fromisoformat(acceptance))
        filed_on = date.fromisoformat(filed).isoformat()
        if (
            not ACCESSION.fullmatch(accession)
            or accession in seen
            or accepted > received
            or filed_on < period
        ):
            raise ValueError("Invalid or conflicting EDGAR money-market filing metadata")
        seen.add(accession)
        rows[period].append(
            {
                "form": form,
                "accession": accession,
                "filing_date": filed_on,
                "edgar_accepted_at_utc": accepted.isoformat(),
            }
        )
    for filings in rows.values():
        filings.sort(key=lambda item: (item["edgar_accepted_at_utc"], item["accession"]))
    return rows


def capture(path):
    requested = datetime.now(UTC)
    response = requests.get(
        SOURCE,
        headers={"User-Agent": "TradingBuddy research (public EDGAR filing validation)"},
        timeout=(5, 12),
        allow_redirects=False,
    )
    received = datetime.now(UTC)
    body = response.content
    publish(
        safe_path(path),
        {
            "url": SOURCE,
            "request_started_at_utc": requested.isoformat(),
            "response_received_at_utc": received.isoformat(),
            "http_status": response.status_code,
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        },
    )


def replay(path):
    raw = safe_path(path).read_bytes()
    record = json.loads(raw)
    requested = utc(datetime.fromisoformat(record["request_started_at_utc"]))
    received = utc(datetime.fromisoformat(record["response_received_at_utc"]))
    body = base64.b64decode(record["body"], validate=True)
    if (
        record["url"] != SOURCE
        or record["body_sha256"] != sha256(body).hexdigest()
        or received < requested
    ):
        raise ValueError("EDGAR submissions receipt provenance disagrees")
    listing = lookup_periods(body, received) if record["http_status"] == 200 else None
    return {
        "scope": "recent_edgar_registrant_filing_metadata",
        "registrant_cik": CIK,
        "response_received_at_utc": received.isoformat(),
        "http_status": record["http_status"],
        "receipt_sha256": sha256(raw).hexdigest(),
        "periods": {
            period: {
                "status": "registrant_filings_listed"
                if filings
                else "not_listed_in_recent_submissions",
                "filings": filings,
            }
            for period, filings in listing.items()
        }
        if listing is not None
        else None,
        "workbook_class_identifier_mapping": "unverified",
        "point_in_time_transaction_nav": "unverified",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--attempt")
    args = parser.parse_args()
    if (args.mode == "verify") != (args.attempt is not None):
        parser.error("Verification requires an archived attempt; capture creates its own attempt")
    if args.attempt is not None and not ATTEMPT.fullmatch(args.attempt):
        parser.error("Expected a UTC attempt identifier")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        attempt = args.attempt or f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}"
        folder = safe_path(root / ARCHIVE / attempt)
        receipt = safe_path(folder / "response.json")
        if args.mode == "capture":
            capture(receipt)
        report = replay(receipt)
        publish(safe_path(folder / "report.json"), report)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    print(f"EDGAR submissions attempt: {attempt}")
    return 0 if report["periods"] is not None else 3


if __name__ == "__main__":
    raise SystemExit(main())
