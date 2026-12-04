"""Measure historical IEX quote coverage in the preselected opening bar gaps."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from itertools import groupby
from pathlib import Path

import pandas as pd
from audit_iex_opening_gap_trades import ARCHIVE, MINUTE, minute_parameters, read_pages
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import usable_quote
from opening_quote_clock import BOOK_FIELDS

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

TRADE_REPORT_SHA256 = "49beb04572172841473d17bccb5a2c6d781b7018d3aca3f48180e446cbf518a5"


def event_books(rows, minute):
    previous = minute
    for stamp, events in groupby(rows, key=lambda event: event[0]):
        if not previous <= stamp < minute + MINUTE:
            raise ValueError("Quote record outside the ordered, half-open IEX minute")
        previous = stamp
        books = {}
        for _, event in events:
            if usable_quote(event) and (event.get("bx"), event.get("ax")) != ("V", "V"):
                raise ValueError("Two-sided quote disagrees with the requested IEX venue")
            key = tuple(event.get(field) for field in BOOK_FIELDS)
            books[key] = event
        yield stamp, books


def quote_availability(rows, minute):
    qualifying = []
    ambiguous = 0
    for stamp, books in event_books(rows, minute):
        if len(books) > 1:
            ambiguous += 1
        elif usable_quote(next(iter(books.values()))):
            qualifying.append(stamp)

    if qualifying:
        status = "two_sided_quote_present"
    elif rows:
        status = "no_unambiguous_two_sided_quote"
    else:
        status = "no_quotes"
    return {
        "quote_status": status,
        "record_count": len(rows),
        "ambiguous_timestamps": ambiguous,
        "qualifying_timestamps": len(qualifying),
        "first_qualifying_offset_ns": (qualifying[0] - minute).value if qualifying else None,
        "last_qualifying_offset_ns": (qualifying[-1] - minute).value if qualifying else None,
    }


def audit(archive, client):
    source = archive / "opening-gap-trades.json"
    if _check(source, collection=True) != source:
        raise ValueError("Select opening minutes from the verified trade report")
    raw = source.read_bytes()
    if sha256(raw).hexdigest() != TRADE_REPORT_SHA256:
        raise ValueError("Opening gap sample differs from its frozen trade report")
    trade_report = json.loads(raw)
    report = {
        "scope": "historical_iex_quote_coverage_in_frozen_first_opening_bar_gaps",
        "trade_report_sha256": TRADE_REPORT_SHA256,
        "splits": {},
    }
    for split, symbols in trade_report["splits"].items():
        results = {}
        for symbol, gaps in symbols.items():
            windows = []
            for gap in gaps["receipts"]:
                day = gap["session_date_et"]
                minute = pd.Timestamp(gap["minute_utc"])
                path = archive / "opening-gap-quotes" / split / day / f"{symbol}.json"
                request = minute_parameters(symbol, minute)
                rows, receipt = read_pages(path, "quotes", request, client)
                windows.append(
                    {
                        "session_date_et": day,
                        "minute_utc": gap["minute_utc"],
                        "trade_status": gap["trade_status"],
                        **quote_availability(rows, minute),
                        "quotes": receipt,
                    }
                )
            results[symbol] = {
                "sampled_windows": len(windows),
                "quote_status_counts": dict(Counter(row["quote_status"] for row in windows)),
                "receipts": windows,
            }
        report["splits"][split] = results
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect absent exact-minute quotes")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = _check(root / ARCHIVE, collection=True)
        if archive != root / ARCHIVE or not archive.is_dir():
            raise ValueError("Use the existing private feed-coverage archive")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(archive, client)
        output = archive / "opening-gap-quotes.json"
        if _check(output, collection=True) != output:
            raise ValueError("Quote result must remain in the feed-coverage archive")
        publish(output, report)
    except (OSError, RuntimeError, TypeError, KeyError, ValueError) as error:
        parser.error(str(error))
    for split, symbols in report["splits"].items():
        for symbol, result in symbols.items():
            print(
                split, symbol, result["sampled_windows"], json.dumps(result["quote_status_counts"])
            )


if __name__ == "__main__":
    main()
