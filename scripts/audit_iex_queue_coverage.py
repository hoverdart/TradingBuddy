"""Check bid and ask size availability in a verified IEX quote minute."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

import observe_c3_late_iex_quotes as stream
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import usable_quote
from opening_quote_clock import BOOK_FIELDS, LatestBook, boundary_state, later_book
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-queue-coverage-v1")
SECOND = pd.Timedelta(seconds=1)


def queue_coverage(records, start, cutoff):
    slots = [None] * ((cutoff - start) // SECOND)
    receipts_by_cutoff = 0
    for event, row, received in sorted(records, key=lambda record: record[2]):
        received = pd.Timestamp(received)
        if not start <= event < cutoff or event > received:
            raise ValueError("Unexpected IEX quote event or receipt clock")
        if received > cutoff:
            continue
        receipts_by_cutoff += 1
        known_ns = max(received.value, event.value + 1)
        index = (known_ns - start.value - 1) // SECOND.value
        levels_present = (
            (row.get("bx"), row.get("ax")) == ("V", "V")
            and usable_quote(row)
            and type(row["bs"]) is int
            and type(row["as"]) is int
            and row["bp"] < row["ap"]
        )
        key = tuple(row.get(field) for field in BOOK_FIELDS)
        incoming = LatestBook(event.value, {key: (received, levels_present)})
        slots[index] = later_book(slots[index], incoming)

    latest = None
    states = Counter()
    largest_age = None
    for index, incoming in enumerate(slots, start=1):
        if incoming is not None:
            latest = later_book(latest, incoming)
        state = boundary_state(latest, start + index * SECOND)
        status = state["status"]
        if status == "two_sided_quote":
            age = state["event_age_ns"]
            largest_age = age if largest_age is None else max(largest_age, age)
            status = "current_second" if age <= SECOND.value else "earlier_second"
        states[status] += 1
    return {
        "second_boundaries": len(slots),
        "quote_receipts_by_minute_cutoff": receipts_by_cutoff,
        "boundary_status_counts": dict(states),
        "largest_usable_event_age_ns": largest_age,
    }


def audit(root, session):
    start, cutoff = (pd.Timestamp(stamp) for stamp in stream.bounds(session))
    path = checked_path(root / stream.ARCHIVE / str(session) / "late-stream-v1")
    source, records = stream.read_window(path, session, start, cutoff)
    report = {
        "scope": "iex_displayed_size_receipt_coverage",
        "session_date_et": str(session),
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "archive_available_at_utc": source["finished_at_utc"],
        "symbol": stream.SYMBOL,
        "feed": stream.FEED,
        "frames_sha256": source["frames_sha256"],
        "status": "unverified",
    }
    if (
        source["transport_status"] == "verified"
        and not source["in_window_event_after_receipt_conflicts"]
    ):
        report.update(status="verified", **queue_coverage(records, start, cutoff))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing stream archive")
        report = audit(root, args.session)
        if args.retain:
            publish(checked_path(root / ARCHIVE / f"{args.session}.json"), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
