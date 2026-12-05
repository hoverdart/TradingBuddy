"""Inventory fields in the retained quote samples nominated for the odd-lot study."""

import argparse
import base64
import csv
import json
import zlib
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path

import audit_xlf_basket_quotes as basket
import pandas as pd
import requests
from check_forward_coverage import DEFAULT_ROOT
from compare_iex_opening_quotes import (
    PREFLIGHT,
    PREFLIGHT_DEADLINE,
    PREFLIGHT_SESSION,
    PREFLIGHT_START,
    SYMBOLS,
    stream_rows,
    verified_quote_capture,
)
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/odd-lot-quote-fields-v1")
BASKET_DATE = date(2026, 12, 3)
HOLDINGS_ATTEMPT = "20261204T094636172205Z"
BASKET_CUTOFF = pd.Timestamp("2026-12-03T15:00:00Z")
NYSE_PREFIX_BYTES = 65_536
NYSE_COMPRESSED_BYTES = 143_473_449
NYSE_PREFIX_LIMIT = 8 * 1024 * 1024
NYSE_URL = (
    "https://ftp.nyse.com/Reference%20Data%20Samples/Daily_TAQ_Quotes_with_OL_BOLO/"
    "20260501/SPLITS_US_ALL_BOLO/SPLITS_US_ALL_BOLO_CQS_1_20260501.gz"
)
NYSE_FIELDS = (
    "Time",
    "Symbol",
    "Sequence Number",
    "Source of Quote",
    "SIP Msg ID",
    "BOLO Indicator",
    "OL Bid Participant",
    "OL Bid Price",
    "OL Bid Size",
    "OL FINRA Bid MMID",
    "OL Offer Participant",
    "OL Offer Price",
    "OL Offer Size",
    "OL FINRA Offer MMID",
)


def capture_nyse_prefix(destination):
    byte_range = f"bytes=0-{NYSE_PREFIX_BYTES - 1}"
    requested_at = now_utc()
    with requests.get(
        NYSE_URL,
        headers={"Range": byte_range, "Accept-Encoding": "identity"},
        allow_redirects=False,
        timeout=(4, 12),
        stream=True,
    ) as response:
        if response.status_code != 206:
            raise ValueError(f"NYSE did not serve the bounded range: HTTP {response.status_code}")
        body = response.raw.read(NYSE_PREFIX_BYTES + 1)
        received_at = now_utc()
        record = {
            "url": NYSE_URL,
            "range_requested": byte_range,
            "requested_at_utc": requested_at.isoformat(),
            "received_at_utc": received_at.isoformat(),
            "http_status": response.status_code,
            "headers": {
                field: response.headers[field]
                for field in ("Content-Range", "Content-Type", "Date", "ETag", "Last-Modified")
                if field in response.headers
            },
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        }
    verified_nyse_prefix(record)
    publish(destination, record)


def verified_nyse_prefix(record):
    body, received = verify_response(record, NYSE_URL, now_utc())
    last_byte = NYSE_PREFIX_BYTES - 1
    if (
        body is None
        or len(body) != NYSE_PREFIX_BYTES
        or record["http_status"] != 206
        or record["range_requested"] != f"bytes=0-{last_byte}"
        or record["headers"].get("Content-Range") != f"bytes 0-{last_byte}/{NYSE_COMPRESSED_BYTES}"
    ):
        raise ValueError("NYSE prefix does not match the fixed byte range")
    stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
    decoded = stream.decompress(body, NYSE_PREFIX_LIMIT)
    if len(decoded) == NYSE_PREFIX_LIMIT or b"\n" not in decoded:
        raise ValueError("NYSE sample prefix exceeds the decode cap or has no complete lines")
    lines = decoded.split(b"\n")[:-1]
    return [line.decode("ascii").rstrip("\r") for line in lines], received


def field_value(raw):
    if not raw.strip():
        return "blank"
    value = Decimal(raw)
    if not value.is_finite() or value < 0:
        raise ValueError("Invalid numeric value in NYSE BOLO price or size")
    return "zero" if value == 0 else "positive"


def nyse_field_inventory(lines):
    reader = csv.DictReader(lines, delimiter="|")
    if tuple(reader.fieldnames or ()) != NYSE_FIELDS:
        raise ValueError("Unexpected NYSE BOLO sample field layout")
    sources = Counter()
    sides = {side: Counter() for side in ("Bid", "Offer")}
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("Incomplete NYSE BOLO record in sample prefix")
        sources[row["Source of Quote"]] += 1
        for side, counts in sides.items():
            price = field_value(row[f"OL {side} Price"])
            size = field_value(row[f"OL {side} Size"])
            counts[f"{price}_price_and_{size}_size"] += 1
    if not sources:
        raise ValueError("NYSE BOLO sample prefix has no complete records")
    return {
        "complete_records_in_prefix": sum(sources.values()),
        "fields": reader.fieldnames,
        "source_codes": dict(sources),
        "side_field_states": {side: dict(counts) for side, counts in sides.items()},
    }


def nyse_prefix_report(root, *, fetch):
    destination = checked_path(root / ARCHIVE / "2026-05-01-nyse-cqs-1-prefix.http.json")
    if fetch and not destination.is_file():
        capture_nyse_prefix(destination)
    raw = destination.read_bytes()
    record = json.loads(raw)
    lines, received = verified_nyse_prefix(record)
    return {
        "scope": "nyse_cqs_1_bolo_file_prefix",
        "session_date_et": "2026-05-01",
        "url": NYSE_URL,
        "archive_available_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "body_sha256": record["body_sha256"],
        **nyse_field_inventory(lines),
    }


def field_inventory(rows):
    shapes = Counter(tuple(sorted(row)) for row in rows)
    return {
        "records": sum(shapes.values()),
        "shapes": [
            {"fields": fields, "records": count} for fields, count in sorted(shapes.items())
        ],
    }


def audit(root):
    start = PREFLIGHT_START
    cutoff = start + pd.Timedelta(minutes=1)
    frames, verified, finished, _ = verified_quote_capture(
        checked_path(root / PREFLIGHT),
        PREFLIGHT_SESSION,
        start.to_pydatetime(),
        PREFLIGHT_DEADLINE.to_pydatetime(),
        1,
        preflight=True,
    )
    live = {symbol: [] for symbol in SYMBOLS}
    for symbol, _, quote, _ in stream_rows(frames, start, cutoff, received_through=cutoff):
        live[symbol].append(quote)

    holdings = root / basket.ISSUER_ARCHIVE / str(PREFLIGHT_SESSION) / HOLDINGS_ATTEMPT
    raw_holdings, _, holdings_hash = basket.read_source(
        basket.safe_path(holdings / "holdings.json"), "holdings"
    )
    _, records = basket.holdings_table(raw_holdings)
    stocks, _ = basket.equity_tickers(records)
    symbols = tuple(sorted((*stocks, "XLF")))
    directory = root / basket.ARCHIVE / str(BASKET_DATE) / HOLDINGS_ATTEMPT / "minute-context"
    history, evidence = basket.quote_history(
        basket.safe_path(directory / "sip.json"),
        symbols,
        BASKET_CUTOFF,
        "sip",
        None,
        lookback=basket.MINUTE,
    )
    return {
        "scope": "retained_quote_fields_for_odd_lot_source_review",
        "iex_stream": {
            "session_date_et": str(PREFLIGHT_SESSION),
            "start_utc": start.isoformat(),
            "cutoff_utc": cutoff.isoformat(),
            "archive_available_at_utc": finished.isoformat(),
            "frames_sha256": verified["quote_observations"]["frames_sha256"],
            "symbols": {symbol: field_inventory(rows) for symbol, rows in live.items()},
        },
        "sip_historical": {
            "session_date_et": str(BASKET_DATE),
            "start_utc": (BASKET_CUTOFF - basket.MINUTE).isoformat(),
            "cutoff_utc": BASKET_CUTOFF.isoformat(),
            "original_quote_receipt_times": "unobserved",
            "holdings_receipt_sha256": holdings_hash,
            "page_receipts_utc": [clock.isoformat() for clock in evidence["retrieved_at_utc"]],
            "receipt_sha256": evidence["receipt_sha256"],
            "symbols": {"XLF": field_inventory(row for _, row in history["XLF"])},
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    parser.add_argument("--nyse-prefix", action="store_true", help="Inspect the NYSE sample prefix")
    parser.add_argument(
        "--fetch", action="store_true", help="Retrieve a missing NYSE sample prefix"
    )
    args = parser.parse_args()
    if args.fetch and not args.nyse_prefix:
        parser.error("--fetch requires --nyse-prefix")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private quote archive")
        report = nyse_prefix_report(root, fetch=args.fetch) if args.nyse_prefix else audit(root)
        if args.retain:
            name = (
                "2026-05-01-nyse-cqs-1-side-fields.json"
                if args.nyse_prefix
                else "2026-12-04-fields.json"
            )
            publish(checked_path(root / ARCHIVE / name), report)
    except (
        InvalidOperation,
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        zlib.error,
    ) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
