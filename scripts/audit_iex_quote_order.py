"""Inventory timestamp ambiguity in verified IEX top-of-book quote receipts."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import pandas as pd
from audit_iex_queue_coverage import opening_quote_archive
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import usable_quote
from compare_iex_opening_quotes import (
    PREFLIGHT,
    PREFLIGHT_DEADLINE,
    PREFLIGHT_SESSION,
    PREFLIGHT_START,
    SYMBOLS,
    stream_rows,
    verified_quote_capture,
)
from opening_quote_clock import BOOK_FIELDS
from probe_alpaca_stream import MODEL_MINUTES, opening_bounds
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-quote-order-v1")


def usable_book(record):
    return (
        (record.get("bx"), record.get("ax")) == ("V", "V")
        and usable_quote(record)
        and type(record["bs"]) is int
        and type(record["as"]) is int
        and record["bp"] < record["ap"]
    )


def quote_order(records):
    counts = Counter()
    books_by_event = defaultdict(dict)
    high_water = previous_receipt = None
    for event, record, received in records:
        if received < event or (previous_receipt is not None and received < previous_receipt):
            raise ValueError("IEX quote event or receipt clock is invalid")
        if high_water is None or event > high_water[0]:
            high_water = (event, received)
        elif event < high_water[0]:
            label = "same_receipt_time" if received == high_water[1] else "later_receipt_time"
            counts[f"older_event_at_{label}"] += 1
        counts["quote_records"] += 1
        previous_receipt = received
        book = tuple(record.get(field) for field in BOOK_FIELDS)
        books = books_by_event[event]
        if book in books:
            counts["repeated_books_at_same_event_time"] += 1
        else:
            books[book] = (received, usable_book(record))

    for books in books_by_event.values():
        if len(books) == 1:
            _, usable = next(iter(books.values()))
            counts[
                "usable_single_book_timestamps" if usable else "unusable_single_book_timestamps"
            ] += 1
            continue
        prices_and_venues = {(bx, bid, ax, ask) for bx, bid, _, ax, ask, _ in books}
        kind = "sizes_only" if len(prices_and_venues) == 1 else "price_or_venue"
        counts[f"conflicting_timestamps_{kind}"] += 1
        if len({received for received, _ in books.values()}) > 1:
            counts["conflicting_timestamps_with_distinct_first_receipt_times"] += 1
        first_received = min(received for received, _ in books.values())
        if sum(received == first_received for received, _ in books.values()) == 1:
            counts["conflicting_timestamps_initially_with_one_visible_book"] += 1
    return {
        "distinct_event_timestamps": len(books_by_event),
        "counts": dict(sorted(counts.items())),
    }


def inspect_capture(archive, session, opening, deadline, minutes, *, preflight, as_of):
    frames, proof, finished, proof_hash = verified_quote_capture(
        archive, session, opening, deadline, minutes, preflight=preflight
    )
    if finished > as_of:
        return {"status": "pending"}
    start = pd.Timestamp(opening)
    cutoff = start + pd.Timedelta(minutes=minutes)
    by_symbol = {symbol: [] for symbol in SYMBOLS}
    for symbol, event, row, received in stream_rows(frames, start, cutoff, received_through=cutoff):
        by_symbol[symbol].append((event, row, received))
    return {
        "status": "verified",
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "archive_available_at_utc": finished.isoformat(),
        "stream_verification_sha256": proof_hash,
        "frames_sha256": proof["quote_observations"]["frames_sha256"],
        "symbols": {symbol: quote_order(records) for symbol, records in by_symbol.items()},
    }


def audit(root, session=None, *, as_of=None):
    checked_at = as_of if as_of is not None else pd.Timestamp.now(tz="UTC")
    if session is None:
        session = PREFLIGHT_SESSION
        result = inspect_capture(
            checked_path(root / PREFLIGHT),
            session,
            PREFLIGHT_START.to_pydatetime(),
            PREFLIGHT_DEADLINE.to_pydatetime(),
            1,
            preflight=True,
            as_of=checked_at,
        )
    else:
        opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
        archive, reason = opening_quote_archive(root, session, deadline, checked_at)
        result = (
            {"status": reason}
            if reason is not None
            else inspect_capture(
                archive,
                session,
                opening,
                deadline,
                MODEL_MINUTES,
                preflight=False,
                as_of=checked_at,
            )
        )
    return {
        "scope": "iex_websocket_quote_timestamp_audit",
        "session_date_et": str(session),
        "feed": "iex",
        "event_order_basis": "vendor_event_timestamp_and_local_receipt",
        **result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--opening-session", type=date.fromisoformat)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private quote archive")
        report = audit(root, args.opening_session)
        if args.retain and report["status"] == "verified":
            window = "preflight" if args.opening_session is None else "opening"
            name = f"{report['session_date_et']}-{window}.json"
            publish(checked_path(root / ARCHIVE / name), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
