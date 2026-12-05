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
from compare_iex_opening_quotes import history_rows
from opening_quote_clock import BOOK_FIELDS, LatestBook, boundary_state, later_book
from probe_sector_quote_clock import checked_path
from reconcile_c3_late_quotes import historical_archive

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-queue-coverage-v1")
SECOND = pd.Timedelta(seconds=1)


def boundary_books(records, start, cutoff):
    slots = [None] * ((cutoff - start) // SECOND)
    count = 0
    for event, row, received in sorted(
        records, key=lambda record: record[0] if record[2] is None else record[2]
    ):
        if not start <= event < cutoff:
            raise ValueError("Unexpected IEX quote event clock")
        known_ns = event.value + 1
        if received is not None:
            received = pd.Timestamp(received)
            if event > received:
                raise ValueError("IEX quote event follows its receipt")
            known_ns = max(known_ns, received.value)
        if known_ns > cutoff.value:
            continue
        count += 1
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
    boundaries = []
    for index, incoming in enumerate(slots, start=1):
        if incoming is not None:
            latest = later_book(latest, incoming)
        state = boundary_state(latest, start + index * SECOND)
        keys = frozenset(latest.books) if latest is not None else frozenset()
        boundaries.append((state, keys))
    return count, boundaries


def queue_coverage(records, start, cutoff):
    receipts_by_cutoff, boundaries = boundary_books(records, start, cutoff)
    states = Counter()
    largest_age = None
    for state, _ in boundaries:
        status = state["status"]
        if status == "two_sided_quote":
            age = state["event_age_ns"]
            largest_age = age if largest_age is None else max(largest_age, age)
            status = "current_second" if age <= SECOND.value else "earlier_second"
        states[status] += 1
    return {
        "second_boundaries": len(boundaries),
        "quote_receipts_by_minute_cutoff": receipts_by_cutoff,
        "boundary_status_counts": dict(states),
        "largest_usable_event_age_ns": largest_age,
    }


def compare_boundaries(records, history, start, cutoff):
    _, live_grid = boundary_books(records, start, cutoff)
    _, history_grid = boundary_books(((event, row, None) for event, row in history), start, cutoff)
    outcomes = Counter()
    differences = []
    for index, (live, historical) in enumerate(zip(live_grid, history_grid, strict=True), start=1):
        live_state, live_keys = live
        history_state, history_keys = historical
        event = live_state.get("quote_event_at_utc")
        historical_event = history_state.get("quote_event_at_utc")
        if event is None and historical_event is None:
            match = "neither_book_visible"
        elif live_state["status"] == history_state["status"] and event == historical_event:
            match = (
                "same_event_and_books"
                if live_keys == history_keys
                else "same_event_different_books"
            )
        elif live_state["status"] != history_state["status"]:
            match = "different_book_availability"
        else:
            match = "different_latest_events"
        outcomes[match] += 1
        if match not in {"neither_book_visible", "same_event_and_books"}:
            differences.append(
                {
                    "boundary_utc": (start + index * SECOND).isoformat(),
                    "status": match,
                    "stream": live_state,
                    "historical_event_only": history_state,
                }
            )
    return {"boundary_comparison_counts": dict(outcomes), "differences": differences}


def audit(root, session, *, history_as_of=None):
    start, cutoff = (pd.Timestamp(stamp) for stamp in stream.bounds(session))
    scope = "iex_displayed_size_receipt_coverage"
    pending = {"status": "pending", "scope": scope, "session_date_et": str(session)}
    if history_as_of is not None and history_as_of < cutoff + stream.transport.GRACE:
        return pending
    path = checked_path(root / stream.ARCHIVE / str(session) / "late-stream-v1")
    source, records = stream.read_window(path, session, start, cutoff)
    if history_as_of is not None and pd.Timestamp(source["finished_at_utc"]) > history_as_of:
        return pending
    report = {
        "scope": scope,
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
    if history_as_of is not None:
        report["history_comparison"] = {"status": "pending"}
        archive = historical_archive(root, session)
        if report["status"] == "verified" and archive.exists():
            result = history_rows(
                archive, stream.SYMBOL, start, cutoff, cutoff, None, available_by=history_as_of
            )
            if result is not None:
                history, provenance = result
                report["history_comparison"] = {
                    "status": "verified",
                    "original_historical_quote_receipt_times": "unobserved",
                    "evidence_as_of_utc": history_as_of.isoformat(),
                    "archive": provenance,
                    **compare_boundaries(records, history, start, cutoff),
                }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--compare-history-as-of", type=pd.Timestamp)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing stream archive")
        at = args.compare_history_as_of
        if at is not None and (at.tzinfo is None or at > pd.Timestamp.now(tz="UTC")):
            raise ValueError("A timezone-aware current or earlier comparison clock is required")
        at = at.tz_convert("UTC") if at is not None else None
        report = audit(root, args.session, history_as_of=at)
        if args.retain:
            path = root / ARCHIVE / f"{args.session}.json"
            if at is not None:
                stamp = f"{at:%Y%m%dT%H%M%S.%f}{at.nanosecond:03d}Z"
                path = path.with_name(f"{args.session}-history-{stamp}.json")
            publish(checked_path(path), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
