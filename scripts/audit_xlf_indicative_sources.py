"""Identify the XLF indicative feed and check a fixed Alpaca equity-quote window."""

import argparse
import json
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from audit_xlf_basket_sources import INCOMPLETE, WORKBOOK_TYPE, safe_path, worksheet_rows
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_response_bytes, decode_archived_pages, market_rows
from public_http_receipt import request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, FetchError, MissingCredentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-indicative-sources-v1")
DIRECTORY = "https://www.ice.com/publicdocs/data/GIF_Master_Symbol_List.xlsx"
DIRECTORY_PART = "xl/worksheets/sheet2.xml"
SYMBOLS = ("XLF", "XLF.IV", "XLF.NV")
CUTOFF = datetime(2026, 12, 4, 15, tzinfo=UTC)
START = CUTOFF - timedelta(seconds=5)
ATTEMPT = re.compile(r"\d{8}T\d{12}Z")


def directory_entry(body):
    header, *rows = worksheet_rows(body, part=DIRECTORY_PART)
    fields = {"A": "Symbol", "B": "Basket Name", "C": "Basket Region (GIF)", "E": "Currency"}
    fields.update({"V": "GIF Interval", "W": "NMS Interval (GIF)", "AA": "Basket Ticker (GIF)"})
    if any(header.get(column) != name for column, name in fields.items()):
        raise ValueError("Unexpected ICE directory columns")
    (row,) = (row for row in rows if row.get("A") == "XLF.IV")
    if (row["AA"], row["C"], row["E"]) != ("XLF", "GIF", "USD"):
        raise ValueError("ICE directory XLF.IV identity disagrees")
    gif, nms = int(row["V"]), int(row["W"])
    if min(gif, nms) <= 0:
        raise ValueError("ICE directory XLF.IV interval must be positive")
    return {
        "symbol": row["A"],
        "name": row["B"],
        "basket_ticker": row["AA"],
        "channel": row["C"],
        "currency": row["E"],
        "gif_interval_seconds": gif,
        "nms_interval_seconds": nms,
    }


def stock_quote_request(symbol):
    return {
        "symbols": symbol,
        "feed": "sip",
        "asof": "-",
        "start": START.isoformat(),
        "end": CUTOFF.isoformat(),
        "sort": "asc",
        "limit": 10000,
    }


def quote_window(directory, symbol, checked_at):
    params = stock_quote_request(symbol)
    path = safe_path(directory / f"{symbol}-stock-quotes.json")
    raw = path.read_bytes()
    capture = json.loads(raw)
    receipts = [stamp(page["retrieved_at_utc"]) for page in capture["pages"]]
    if (
        not receipts
        or receipts != sorted(receipts)
        or not CUTOFF < receipts[0] <= receipts[-1] <= checked_at
    ):
        raise ValueError("Alpaca quote page handoffs disagree with the evidence clock")
    pages = list(decode_archived_pages(capture, path.name, "quotes", params))
    rows = market_rows(pages, "quotes", symbols=(symbol,))[symbol]
    if any(not START <= event <= CUTOFF for event, _ in rows):
        raise ValueError(f"Alpaca returned a {symbol} quote outside the fixed request window")
    return {
        "stock_quote_count": len(rows),
        "page_count": len(pages),
        "last_page_handoff_utc": receipts[-1].isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
    }


def audit(directory, checked_at):
    raw = safe_path(directory / "ice-directory.json").read_bytes()
    record = json.loads(raw)
    body, received = verify_response(record, DIRECTORY, checked_at)
    content_type = record["headers"].get("Content-Type", "").split(";", 1)[0].lower()
    if body is None or record["http_status"] != 200 or content_type != WORKBOOK_TYPE:
        raise ValueError("ICE master directory workbook is unavailable")
    entry = directory_entry(body)
    quotes = {symbol: quote_window(directory, symbol, checked_at) for symbol in SYMBOLS}
    return {
        "scope": "xlf_indicative_source_metadata_and_stock_quote_coverage",
        "ice_directory": {
            "url": DIRECTORY,
            "received_at_utc": received.isoformat(),
            "body_sha256": record["body_sha256"],
            "receipt_sha256": sha256(raw).hexdigest(),
            **entry,
        },
        "alpaca_stock_quote_window": {
            "start_utc_inclusive": START.isoformat(),
            "end_utc_inclusive": CUTOFF.isoformat(),
            "feed": "sip",
            "symbols": quotes,
        },
        "original_indicative_receipt": "unobserved",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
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
        directory = safe_path(root / ARCHIVE / attempt)
        if args.mode == "capture":
            client = HistoricalReceiptClient(Credentials.from_environment())
            publish(safe_path(directory / "ice-directory.json"), request(DIRECTORY))
            for symbol in SYMBOLS:
                path = safe_path(directory / f"{symbol}-stock-quotes.json")
                archived_response_bytes(path, "quotes", stock_quote_request(symbol), client)
        report = audit(directory, datetime.now(UTC))
        publish(safe_path(directory / "report.json"), report)
    except (*INCOMPLETE, FetchError, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps({"attempt": attempt, **report}, sort_keys=True))


if __name__ == "__main__":
    main()
