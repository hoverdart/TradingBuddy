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
from tradingbuddy.research.cta_odd_lots import publication_batches
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/odd-lot-quote-fields-v1")
BASKET_DATE = date(2026, 12, 3)
HOLDINGS_ATTEMPT = "20261204T094636172205Z"
BASKET_CUTOFF = pd.Timestamp("2026-12-03T15:00:00Z")
NYSE_PREFIX_BYTES = 65_536
NYSE_COMPRESSED_BYTES = {1: 143_473_449, 20: 865_415_150, 24: 576_275_014}
NYSE_PREFIX_LIMIT = 8 * 1024 * 1024
NYSE_SESSION = date(2026, 5, 1)
NYSE_DIRECTORY = (
    "https://ftp.nyse.com/Reference%20Data%20Samples/Daily_TAQ_Quotes_with_OL_BOLO/"
    "20260501/SPLITS_US_ALL_BOLO/"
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


def nyse_url(channel):
    return f"{NYSE_DIRECTORY}SPLITS_US_ALL_BOLO_CQS_{channel}_20260501.gz"


def capture_gzip_prefix(destination, url, compressed_bytes, *, prefix_bytes):
    byte_range = f"bytes=0-{prefix_bytes - 1}"
    requested_at = now_utc()
    with requests.get(
        url,
        headers={"Range": byte_range, "Accept-Encoding": "identity"},
        allow_redirects=False,
        timeout=(4, 12),
        stream=True,
    ) as response:
        if response.status_code != 206:
            raise ValueError(f"NYSE did not serve the bounded range: HTTP {response.status_code}")
        body = response.raw.read(prefix_bytes + 1)
        received_at = now_utc()
        record = {
            "url": url,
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
    verified_gzip_prefix(record, url, compressed_bytes, prefix_bytes=prefix_bytes)
    publish(destination, record)


def verified_gzip_prefix(record, url, compressed_bytes, *, prefix_bytes):
    body, received = verify_response(record, url, now_utc())
    last_byte = prefix_bytes - 1
    if (
        body is None
        or len(body) != prefix_bytes
        or record["http_status"] != 206
        or record["range_requested"] != f"bytes=0-{last_byte}"
        or record["headers"].get("Content-Range") != f"bytes 0-{last_byte}/{compressed_bytes}"
    ):
        raise ValueError("NYSE prefix does not match the fixed byte range")
    stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
    decoded = stream.decompress(body, NYSE_PREFIX_LIMIT)
    if len(decoded) == NYSE_PREFIX_LIMIT or b"\n" not in decoded:
        raise ValueError("NYSE sample prefix exceeds the decode cap or has no complete lines")
    lines = decoded.split(b"\n")[:-1]
    return [line.decode("ascii").rstrip("\r") for line in lines], received


def verified_nyse_prefix(record, *, channel=1):
    return verified_gzip_prefix(
        record, nyse_url(channel), NYSE_COMPRESSED_BYTES[channel], prefix_bytes=NYSE_PREFIX_BYTES
    )


def field_value(raw):
    if not raw.strip():
        return "blank"
    value = Decimal(raw)
    if not value.is_finite() or value < 0:
        raise ValueError("Invalid numeric value in NYSE BOLO price or size")
    return "zero" if value == 0 else "positive"


def nyse_rows(lines):
    reader = csv.DictReader(lines, delimiter="|")
    if tuple(reader.fieldnames or ()) != NYSE_FIELDS:
        raise ValueError("Unexpected NYSE BOLO sample field layout")
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("Incomplete NYSE BOLO record in sample prefix")
        yield row


def nyse_field_inventory(lines):
    sources = Counter()
    sides = {side: Counter() for side in ("Bid", "Offer")}
    for row in nyse_rows(lines):
        sources[row["Source of Quote"]] += 1
        for side, counts in sides.items():
            price = field_value(row[f"OL {side} Price"])
            size = field_value(row[f"OL {side} Size"])
            counts[f"{price}_price_and_{size}_size"] += 1
    if not sources:
        raise ValueError("NYSE BOLO sample prefix has no complete records")
    return {
        "complete_records_in_prefix": sum(sources.values()),
        "fields": list(NYSE_FIELDS),
        "source_codes": dict(sources),
        "side_field_states": {side: dict(counts) for side, counts in sides.items()},
    }


def nyse_book_inventory(lines):
    batches = list(publication_batches(nyse_rows(lines), NYSE_SESSION))
    if len(batches) < 2:
        raise ValueError("The CTA prefix must include a successor to its first publication group")
    *complete, trailing = batches
    books = {}
    for batch in complete:
        books.update(batch.changes)
    by_side = {}
    for name in ("bid", "offer"):
        states = Counter()
        for book in books.values():
            side = getattr(book, name)
            if side is None:
                states["unknown"] += 1
            elif side.price is None:
                states["cleared"] += 1
            elif side.size is None or side.size == 0:
                states["price_with_unusable_size"] += 1
            else:
                states["price_and_positive_size"] += 1
        by_side[name] = dict(states)
    return {
        "first_sip_publication_utc": complete[0].published_at.isoformat(),
        "last_reconstructed_sip_publication_utc": complete[-1].published_at.isoformat(),
        "original_quote_receipt_times": "unobserved",
        "reconstructed_records": sum(batch.records for batch in complete),
        "reconstructed_publication_groups": len(complete),
        "cross_symbol_sequence_reversals_in_reconstructed_groups": sum(
            batch.cross_symbol_sequence_reversals for batch in complete
        ),
        "trailing_sip_publication_utc": trailing.published_at.isoformat(),
        "complete_rows_in_withheld_trailing_group": trailing.records,
        "symbols_reconstructed": len(books),
        "candidate_symbols_reconstructed": sorted(set(SYMBOLS) & books.keys()),
        "final_side_states": by_side,
    }


def nyse_prefix_report(root, *, channel, fetch, decode_cta):
    destination = checked_path(root / ARCHIVE / f"2026-05-01-nyse-cqs-{channel}-prefix.http.json")
    if fetch and not destination.is_file():
        capture_gzip_prefix(
            destination,
            nyse_url(channel),
            NYSE_COMPRESSED_BYTES[channel],
            prefix_bytes=NYSE_PREFIX_BYTES,
        )
    raw = destination.read_bytes()
    record = json.loads(raw)
    lines, received = verified_nyse_prefix(record, channel=channel)
    return {
        "scope": "nyse_cta_bolo_book_prefix"
        if decode_cta
        else f"nyse_cqs_{channel}_bolo_file_prefix",
        "session_date_et": str(NYSE_SESSION),
        "url": nyse_url(channel),
        "archive_available_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "body_sha256": record["body_sha256"],
        **(nyse_book_inventory(lines) if decode_cta else nyse_field_inventory(lines)),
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
    parser.add_argument("--nyse-channel", type=int, choices=NYSE_COMPRESSED_BYTES, default=1)
    parser.add_argument("--decode-cta", action="store_true", help="Reconstruct the CTA BOLO sides")
    parser.add_argument(
        "--fetch", action="store_true", help="Retrieve a missing NYSE sample prefix"
    )
    args = parser.parse_args()
    if args.fetch and not args.nyse_prefix:
        parser.error("--fetch requires --nyse-prefix")
    if args.decode_cta and not args.nyse_prefix:
        parser.error("--decode-cta requires --nyse-prefix")
    if args.nyse_channel != 1 and not args.nyse_prefix:
        parser.error("--nyse-channel requires --nyse-prefix")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private quote archive")
        report = (
            nyse_prefix_report(
                root, channel=args.nyse_channel, fetch=args.fetch, decode_cta=args.decode_cta
            )
            if args.nyse_prefix
            else audit(root)
        )
        if args.retain:
            if args.decode_cta:
                name = f"2026-05-01-nyse-cqs-{args.nyse_channel}-book-updates.json"
            elif args.nyse_prefix:
                name = f"2026-05-01-nyse-cqs-{args.nyse_channel}-side-fields.json"
            else:
                name = "2026-12-04-fields.json"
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
