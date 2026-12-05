"""Check whether a State Street workbook supplies the dated Class G transaction NAV."""

import argparse
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from audit_xlf_basket_sources import INCOMPLETE, WORKBOOK_TYPE, safe_path, worksheet_rows
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import request, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-money-market-nav-v1")
BASE_URL = "https://www.ssga.com/library-content/products/fund-data/cash/us/"
CLASSES = {"SSOXX": "857492466", "GVSXX": "857492185"}
TARGET_CLASS = "SSOXX"
FUND_NAME = "State Street Institutional U.S. Government Money Market Fund"
ATTEMPT = re.compile(r"\d{8}T\d{12}Z")
DATE = re.compile(r"\d{8}")


def source_url(ticker):
    return f"{BASE_URL}navhist-us-en-{ticker.lower()}.xlsx"


def nav_rows(raw, ticker):
    rows = worksheet_rows(raw)
    identity = [{"A": "Ticker Symbol:", "B": ticker}, {"A": "Cusip", "B": CLASSES[ticker]}]
    if len(rows) < 3 or rows[:2] != identity or not rows[2].get("B", "").startswith(FUND_NAME):
        raise ValueError(f"Workbook identity disagrees with the {ticker} source")
    (header,) = (index for index, row in enumerate(rows) if row.get("A") == "BUSINESS_DATE")
    (market_column,) = (key for key, value in rows[header].items() if value == "MTM NAV")
    (transaction_column,) = (
        key for key, value in rows[header].items() if value == "Transaction NAV"
    )
    navs = {}
    for row in rows[header + 1 :]:
        value = row.get("A", "")
        if not DATE.fullmatch(value):
            continue
        effective = date.fromisoformat(value)
        mark = {
            "market_based_nav": Decimal(row[market_column]),
            "transaction_nav": Decimal(row[transaction_column]),
        }
        if effective in navs or any(not price.is_finite() or price <= 0 for price in mark.values()):
            raise ValueError(f"Unexpected or duplicate {ticker} NAV on {effective}")
        navs[effective] = {name: str(price) for name, price in mark.items()}
    return navs


def audit_source(directory, ticker, effective, cutoff, checked_at):
    raw = safe_path(directory / f"{ticker.lower()}.json").read_bytes()
    record = json.loads(raw)
    url = source_url(ticker)
    body, received = verify_response(record, url, checked_at)
    if body is None:
        raise ValueError("Workbook receipt is after the audit clock")
    result = {
        "source_url": url,
        "receipt_sha256": sha256(raw).hexdigest(),
        "body_sha256": record["body_sha256"],
        "http_status": record["http_status"],
        "transport_error": record["error"],
        "receipt_at_utc": received.isoformat(),
        "received_by_decision": received <= cutoff,
    }
    content_type = record["headers"].get("Content-Type", "").split(";", 1)[0].lower()
    if record["http_status"] != 200 or record["error"] is not None or content_type != WORKBOOK_TYPE:
        return {**result, "status": "workbook_unavailable"}
    daily_marks = nav_rows(body, ticker)
    return {
        **result,
        "status": "dated_nav_observed" if effective in daily_marks else "dated_nav_absent",
        "workbook_ticker": ticker,
        "workbook_cusip": CLASSES[ticker],
        "latest_business_date": max(daily_marks).isoformat() if daily_marks else None,
        "dated_nav": daily_marks.get(effective),
    }


def audit(directory, session, checked_at):
    calendar = schedule(str(session - timedelta(days=14)), str(session))
    if len(calendar) < 2 or calendar.index[-1].date() != session:
        raise ValueError("Expected an exchange session and its preceding session")
    effective = calendar.index[-2].date()
    cutoff = calendar.open.iloc[-1].to_pydatetime() + timedelta(minutes=30)
    sources = {
        ticker: audit_source(directory, ticker, effective, cutoff, checked_at) for ticker in CLASSES
    }
    target = sources[TARGET_CLASS]
    return {
        "scope": "xlf_money_market_transaction_nav_source_only",
        "research_session_date_et": session.isoformat(),
        "required_nav_date_et": effective.isoformat(),
        "decision_cutoff_at_utc": cutoff.isoformat(),
        "required_class": TARGET_CLASS,
        "exact_class_transaction_nav_known_by_cutoff": (
            target["status"] == "dated_nav_observed" and target["received_by_decision"]
        ),
        "sources": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--attempt")
    args = parser.parse_args()
    if (args.mode == "verify") != (args.attempt is not None):
        parser.error("Verification requires an existing attempt, and capture creates one")
    if args.attempt is not None and not ATTEMPT.fullmatch(args.attempt):
        parser.error("Expected a UTC attempt identifier")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        attempt = args.attempt or f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}"
        directory = safe_path(root / ARCHIVE / args.session.isoformat() / attempt)
        if args.mode == "capture":
            for ticker in CLASSES:
                publish(
                    safe_path(directory / f"{ticker.lower()}.json"), request(source_url(ticker))
                )
        report = audit(directory, args.session, datetime.now(UTC))
        publish(safe_path(directory / "report.json"), report)
    except INCOMPLETE as error:
        parser.error(str(error))
    print(json.dumps({"attempt": attempt, **report}, sort_keys=True))
    return 0 if report["exact_class_transaction_nav_known_by_cutoff"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
