"""Reconcile sector-pilot dividend records with the issuer's dated history."""

import argparse
import base64
import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

import requests
from check_sector_data_pilot import ARCHIVE, END, START, SYMBOLS, action_request, archived_pages

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

SOURCE = "https://www.ssga.com/bin/v1/ssmp/fund/dividend-distribution"
COMPONENTS = ("dividend", "shortTeamCapital", "longTeamCapital")


def issuer_request(symbol):
    return dict(country="us", language="en", role="intermediary", product="etfs", ticker=symbol)


def issuer_history_receipt(symbol, path, fetch, *, available_by=None):
    request = issuer_request(symbol)
    if not path.exists():
        if not fetch:
            raise ValueError(f"Missing issuer history for {symbol}. Use --fetch.")
        response = requests.get(SOURCE, params=request, timeout=30)
        response.raise_for_status()
        body = response.content
        publish(
            path,
            {
                "url": SOURCE,
                "request": request,
                "retrieved_at_utc": datetime.now(UTC).isoformat(),
                "sha256": hashlib.sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode("ascii"),
            },
        )
    raw = path.read_bytes()
    capture = json.loads(raw)
    received = utc(datetime.fromisoformat(capture["retrieved_at_utc"]))
    if available_by is not None and received > available_by:
        return None
    body = base64.b64decode(capture["body"], validate=True)
    if (
        capture["url"] != SOURCE
        or capture["request"] != request
        or hashlib.sha256(body).hexdigest() != capture["sha256"]
    ):
        raise ValueError(f"Changed issuer history for {symbol}")
    return body, received, hashlib.sha256(raw).hexdigest()


def issuer_payments(symbol, path, fetch, *, start=START, end=END):
    body, _, _ = issuer_history_receipt(symbol, path, fetch)
    return parse_issuer_payments(body, symbol, start, end)


def parse_issuer_payments(body, symbol, start, end, *, include_record_date=False):
    rows = json.loads(body, parse_float=Decimal)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Empty or invalid issuer history for {symbol}")
    payments = {}
    for row in rows:
        ex = datetime.strptime(row["exDate"], "%m/%d/%Y").date().isoformat()
        if not start <= ex <= end:
            continue
        pay = datetime.strptime(row["payableDate"], "%m/%d/%Y").date().isoformat()
        amounts = [Decimal(str(row[key])) for key in COMPONENTS if row[key] not in ("", "-", None)]
        if ex in payments or pay < ex or any(not amt.is_finite() or amt < 0 for amt in amounts):
            raise ValueError(f"Ambiguous or invalid issuer payment for {symbol} on {ex}")
        total = sum(amounts, Decimal(0))
        if not total:
            raise ValueError(f"Missing issuer distribution amount for {symbol} on {ex}")
        if include_record_date:
            record = row.get("recordDate")
            record = datetime.strptime(record, "%m/%d/%Y").date().isoformat() if record else None
            payments[ex] = (pay, total, record)
        else:
            payments[ex] = (pay, total)
    return payments


def reconcile(vendor, issuer):
    by_date = {}
    for row in vendor:
        ex = date.fromisoformat(row["ex_date"]).isoformat()
        amount = Decimal(str(row["rate"]))
        if not START <= ex <= END or not amount.is_finite() or amount <= 0 or ex in by_date:
            raise ValueError(f"Ambiguous or invalid vendor distribution on {ex}")
        by_date[ex] = amount
    shared = sorted(by_date.keys() & issuer.keys())
    return {
        "vendor_only": sorted(by_date.keys() - issuer.keys()),
        "issuer_only": sorted(issuer.keys() - by_date.keys()),
        "matched_dates": [
            {
                "ex_date": ex,
                "issuer_payable_date": issuer[ex][0],
                "exact_amount_match": by_date[ex] == issuer[ex][1],
            }
            for ex in shared
        ],
    }


def audit(root, fetch=False):
    root = _check(root, collection=True)
    if "quarantine" not in root.parts:
        raise ValueError("Issuer archives must stay in quarantine")
    action_path = root / "actions.json"
    locations = {symbol: root / "issuer" / f"{symbol}.json" for symbol in SYMBOLS}
    output = root / "issuer-comparison.json"
    for path in (action_path, output, *locations.values()):
        if _check(path, collection=True) != path:
            raise ValueError(f"Symlink in sector archive: {path.name}")
    rows = {symbol: [] for symbol in SYMBOLS}
    for page in archived_pages(action_path, "corporate_actions", action_request(), None):
        for event in page["corporate_actions"]["cash_dividends"]:
            rows[event["symbol"]].append(event)
    report = {
        "vendor_archive_sha256": sha256(action_path),
        "first_publication_available": False,
        "funds": {},
    }
    for symbol, path in locations.items():
        payments = issuer_payments(symbol, path, fetch)
        report["funds"][symbol] = {
            "issuer_archive_sha256": sha256(path),
            **reconcile(rows[symbol], payments),
        }
    publish(output, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing issuer archives")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(ARCHIVE, fetch=args.fetch), indent=2))
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
