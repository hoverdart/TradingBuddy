"""Audit event-clock quote coverage over the IEX bar-gap opening and adjacent sessions."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from audit_approved_feed_coverage import ARCHIVE
from audit_iex_opening_gap_quotes import event_books
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import usable_quote
from compare_iex_opening_quotes import history_rows
from opening_quote_clock import BOOK_FIELDS, LatestBook, boundary_state, price_only_state
from probe_alpaca_stream import MINUTE, MODEL_MINUTES, SYMBOLS
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

BAR_RECHECK_SHA256 = "cfdeb5735ef733f755f0688e381c39bfee4270f00a5377f00e614bbbd3d07546"
BOOK_FIELD_NAMES = {
    "bx": "bid_exchange",
    "bp": "bid_price",
    "bs": "bid_size",
    "ax": "ask_exchange",
    "ap": "ask_price",
    "as": "ask_size",
}


def opening_quote_grid(rows, opening, *, minutes=MODEL_MINUTES, compare_price_agreement=False):
    if minutes <= 0:
        raise ValueError("Expected at least one opening minute")
    cutoffs = []
    cursor = 0
    for index in range(minutes):
        minute = opening + index * MINUTE
        boundary = minute + MINUTE
        start = cursor
        while cursor < len(rows) and rows[cursor][0] < boundary:
            cursor += 1
        latest = None
        qualifying = 0
        for stamp, books in event_books(rows[start:cursor], minute):
            usable = {key: (None, usable_quote(row)) for key, row in books.items()}
            latest = LatestBook(stamp.value, usable)
            if len(usable) == 1 and next(iter(usable.values()))[1]:
                qualifying += 1
        latest_summary = (
            boundary_state(latest, boundary) if latest is not None else {"status": "no_quote_event"}
        )
        if latest_summary["status"] == "conflicting_quotes":
            latest_summary["competing_books"] = len(latest.books)
            latest_summary["differing_book_fields"] = [
                BOOK_FIELD_NAMES[field]
                for position, field in enumerate(BOOK_FIELDS)
                if len({key[position] for key in latest.books}) > 1
            ]
        cutoffs.append(
            {
                "boundary_utc": boundary.isoformat(),
                "records": cursor - start,
                "unambiguous_two_sided_timestamps": qualifying,
                "latest_quote": latest_summary,
                **(
                    {"price_only_latest_quote": price_only_state(latest, latest_summary)}
                    if compare_price_agreement
                    else {}
                ),
            }
        )
    if cursor != len(rows):
        raise ValueError("Historical quote event outside the exact opening grid")
    ages = [
        item["latest_quote"]["event_age_ns"]
        for item in cutoffs
        if item["latest_quote"]["status"] == "two_sided_quote"
    ]
    return {
        "records": len(rows),
        "minutes_with_a_two_sided_quote": sum(
            item["unambiguous_two_sided_timestamps"] > 0 for item in cutoffs
        ),
        "latest_quote_status_counts": dict(
            Counter(item["latest_quote"]["status"] for item in cutoffs)
        ),
        "max_latest_two_sided_age_ns": max(ages, default=None),
        "cutoffs": cutoffs,
    }


def read_bar_gap_case(archive):
    source = safe_read(archive / "opening-gap-session-rechecks.json")
    if sha256(source).hexdigest() != BAR_RECHECK_SHA256:
        raise ValueError("Study dates must match the retained IEX bar recheck")
    (case,) = json.loads(source)["cases"]
    return case


def audit(archive, client, *, compare_price_agreement=False):
    case = read_bar_gap_case(archive)
    result = {
        "scope": "historical_iex_opening_quote_grid_for_full_session_bar_gap_and_adjacent_sessions",
        "gap_session_et": case["gap_session_et"],
        "bar_recheck_sha256": BAR_RECHECK_SHA256,
        "clock": "historical_event_only",
        "sessions": {},
    }
    for day, bar_rechecks in sorted(case["sessions"].items()):
        (session,) = schedule(day, day).itertuples()
        opening = session.open
        end = opening + MODEL_MINUTES * MINUTE
        if end > session.close:
            raise ValueError("Expected all opening quote minutes inside the regular session")
        symbols = {}
        for symbol in SYMBOLS:
            path = archive / "opening-gap-quote-grid" / day / f"{symbol}.json"
            rows, receipt = history_rows(path, symbol, opening, end, end, client)
            symbols[symbol] = {
                "regular_session_positive_volume_iex_bars": bar_rechecks[symbol][
                    "positive_volume_bar_count"
                ],
                **opening_quote_grid(
                    rows, opening, compare_price_agreement=compare_price_agreement
                ),
                "historical_quote_receipt": receipt,
            }
        cutoffs = list(zip(*(symbols[symbol]["cutoffs"] for symbol in SYMBOLS), strict=True))
        result["sessions"][day] = {
            "opening_at_utc": opening.isoformat(),
            "opening_window_end_utc": end.isoformat(),
            "both_have_two_sided_quotes_in_minute": sum(
                all(item["unambiguous_two_sided_timestamps"] > 0 for item in pair)
                for pair in cutoffs
            ),
            "both_latest_quotes_two_sided": sum(
                all(item["latest_quote"]["status"] == "two_sided_quote" for item in pair)
                for pair in cutoffs
            ),
            "symbols": symbols,
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect absent scoped quote history")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = root / ARCHIVE
        if _check(archive, collection=True) != archive:
            raise ValueError("Quote-grid archive path contains a symlink")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(archive, client)
        target = archive / "opening-gap-quote-boundaries.json"
        if _check(target, collection=True) != target:
            raise ValueError("Quote-grid output contains a symlink")
        publish(target, report)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    for day, session in report["sessions"].items():
        print(
            day,
            session["both_latest_quotes_two_sided"],
            json.dumps(
                {
                    symbol: {
                        key: result[key]
                        for key in (
                            "records",
                            "latest_quote_status_counts",
                            "max_latest_two_sided_age_ns",
                        )
                    }
                    for symbol, result in session["symbols"].items()
                }
            ),
        )


if __name__ == "__main__":
    main()
