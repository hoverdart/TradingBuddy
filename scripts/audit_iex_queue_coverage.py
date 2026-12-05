"""Check bid and ask size availability at verified IEX receipt boundaries."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

import observe_c3_late_iex_quotes as stream
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import usable_quote
from compare_iex_opening_quotes import (
    PREFLIGHT,
    PREFLIGHT_DEADLINE,
    PREFLIGHT_SESSION,
    PREFLIGHT_START,
    SYMBOLS,
    history_rows,
    stream_rows,
    verified_quote_capture,
)
from opening_quote_clock import (
    BOOK_FIELDS,
    LatestBook,
    boundary_state,
    later_book,
    price_only_state,
)
from probe_alpaca_stream import MODEL_MINUTES, opening_bounds
from probe_sector_quote_clock import checked_path
from reconcile_c3_late_quotes import historical_archive
from verify_alpaca_stream import opening_capture

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-queue-coverage-v1")
SECOND = pd.Timedelta(seconds=1)


class ReceiptGrid:
    def __init__(self, start, cutoff):
        duration = cutoff - start
        if duration <= pd.Timedelta(0) or duration % SECOND:
            raise ValueError("Displayed-size coverage requires a whole-second window")
        self.start = start
        self.cutoff = cutoff
        self.slots = [None] * (duration // SECOND)
        self.count = 0

    def add(self, event, row, received):
        if not self.start <= event < self.cutoff:
            raise ValueError("Unexpected IEX quote event clock")
        known_ns = event.value + 1
        if received is not None:
            received = pd.Timestamp(received)
            if event > received:
                raise ValueError("IEX quote event follows its receipt")
            known_ns = max(known_ns, received.value)
        if known_ns > self.cutoff.value:
            return
        self.count += 1
        index = (known_ns - self.start.value - 1) // SECOND.value
        latest = self.slots[index]
        if latest is None or event.value > latest.event_ns:
            latest = self.slots[index] = LatestBook(event.value, {})
        if event.value < latest.event_ns:
            return
        levels_present = (
            (row.get("bx"), row.get("ax")) == ("V", "V")
            and usable_quote(row)
            and type(row["bs"]) is int
            and type(row["as"]) is int
            and row["bp"] < row["ap"]
        )
        key = tuple(row.get(field) for field in BOOK_FIELDS)
        earlier = latest.books.get(key)
        if earlier is None or (
            received is not None and earlier[0] is not None and received < earlier[0]
        ):
            latest.books[key] = (received, levels_present)

    def boundaries(self, *, price_only=False):
        latest = None
        boundaries = []
        for index, incoming in enumerate(self.slots, start=1):
            if incoming is not None:
                latest = later_book(latest, LatestBook(incoming.event_ns, incoming.books.copy()))
            state = boundary_state(latest, self.start + index * SECOND)
            if price_only:
                state = price_only_state(latest, state)
            keys = frozenset(latest.books) if latest is not None else frozenset()
            boundaries.append((state, keys))
        return boundaries


def receipt_grid(records, start, cutoff):
    grid = ReceiptGrid(start, cutoff)
    for event, row, received in records:
        grid.add(event, row, received)
    return grid


def boundary_books(records, start, cutoff):
    grid = receipt_grid(records, start, cutoff)
    return grid.count, grid.boundaries()


def capture_grids(frames, start, cutoff):
    grids = {symbol: ReceiptGrid(start, cutoff) for symbol in SYMBOLS}
    for symbol, event, row, received in stream_rows(frames, start, cutoff):
        grids[symbol].add(event, row, received)
    return grids


def queue_coverage(records, start, cutoff):
    receipts_by_cutoff, boundaries = boundary_books(records, start, cutoff)
    return summarize_coverage(receipts_by_cutoff, boundaries)


def summarize_coverage(receipts_by_cutoff, boundaries):
    states = Counter()
    largest_age = None
    for state, _ in boundaries:
        status = state["status"]
        if status == "two_sided_quote":
            age = state["event_age_ns"]
            largest_age = age if largest_age is None else max(largest_age, age)
            status = "current_second" if age <= SECOND.value else "earlier_second"
        states[status] += 1
    count_field = (
        "quote_receipts_by_minute_cutoff"
        if len(boundaries) <= 60
        else "quote_receipts_by_window_cutoff"
    )
    return {
        "second_boundaries": len(boundaries),
        count_field: receipts_by_cutoff,
        "boundary_status_counts": dict(states),
        "largest_usable_event_age_ns": largest_age,
    }


def compare_boundaries(live_grid, history_grid, start):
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


def compare_history(path, symbol, live_grid, start, cutoff, finished, as_of):
    if not path.exists():
        return {"status": "pending"}
    result = history_rows(path, symbol, start, cutoff, finished, None, available_by=as_of)
    if result is None:
        return {"status": "pending"}
    history, provenance = result
    _, history_grid = boundary_books(((event, row, None) for event, row in history), start, cutoff)
    return {
        "status": "verified",
        "original_historical_quote_receipt_times": "unobserved",
        "evidence_as_of_utc": as_of.isoformat(),
        "archive": provenance,
        **compare_boundaries(live_grid, history_grid, start),
    }


def audit_capture(archive, session, start, cutoff, deadline, minutes, as_of, *, preflight):
    frames, verification, finished, verification_hash = verified_quote_capture(
        archive, session, start.to_pydatetime(), deadline, minutes, preflight=preflight
    )
    if as_of is not None and as_of < finished:
        return {"status": "pending"}

    symbols = {}
    for symbol, grid in capture_grids(frames, start, cutoff).items():
        boundaries = grid.boundaries()
        symbols[symbol] = summarize_coverage(grid.count, boundaries)
        if as_of is not None:
            path = checked_path(archive / "same-feed-history" / f"{symbol}.json")
            symbols[symbol]["history_comparison"] = compare_history(
                path, symbol, boundaries, start, cutoff, finished, as_of
            )
    return {
        "status": "verified",
        "archive_available_at_utc": finished.isoformat(),
        "frames_sha256": verification["quote_observations"]["frames_sha256"],
        "stream_verification_sha256": verification_hash,
        "symbols": symbols,
    }


def audit_preflight(root, *, history_as_of=None):
    start = PREFLIGHT_START
    cutoff = start + pd.Timedelta(minutes=1)
    report = {
        "scope": "iex_regular_session_preflight_displayed_size_coverage",
        "session_date_et": str(PREFLIGHT_SESSION),
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "feed": stream.FEED,
        "status": "pending",
    }
    if history_as_of is not None and history_as_of < PREFLIGHT_DEADLINE:
        return report
    return {
        **report,
        **audit_capture(
            checked_path(root / PREFLIGHT),
            PREFLIGHT_SESSION,
            start,
            cutoff,
            PREFLIGHT_DEADLINE.to_pydatetime(),
            1,
            history_as_of,
            preflight=True,
        ),
    }


def opening_quote_archive(root, session, deadline, checked_at):
    if checked_at < deadline:
        return None, "pending"
    archive, manifest, reason = opening_capture(root, session, checked_at, MODEL_MINUTES)
    if reason is not None:
        return None, reason
    if "quotes" not in json.loads(manifest)["subscription"]:
        return None, "quotes_not_subscribed"
    if not checked_path(archive / "verification.json").is_file():
        return None, "verification_not_observed"
    return archive, None


def audit_opening(root, session, *, history_as_of=None):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    start = pd.Timestamp(opening)
    cutoff = start + pd.Timedelta(minutes=MODEL_MINUTES)
    checked_at = history_as_of if history_as_of is not None else pd.Timestamp.now(tz="UTC")
    archive, reason = opening_quote_archive(root, session, deadline, checked_at)
    report = {
        "scope": "iex_full_opening_displayed_size_coverage",
        "session_date_et": str(session),
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "feed": stream.FEED,
    }
    if reason is not None:
        return {**report, "status": reason}
    return {
        **report,
        **audit_capture(
            archive, session, start, cutoff, deadline, MODEL_MINUTES, history_as_of, preflight=False
        ),
    }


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
        count, boundaries = boundary_books(records, start, cutoff)
        report.update(status="verified", **summarize_coverage(count, boundaries))
    if history_as_of is not None:
        report["history_comparison"] = {"status": "pending"}
        if report["status"] == "verified":
            report["history_comparison"] = compare_history(
                historical_archive(root, session),
                stream.SYMBOL,
                boundaries,
                start,
                cutoff,
                cutoff,
                history_as_of,
            )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--opening-session", type=date.fromisoformat)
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
        if args.preflight:
            report = audit_preflight(root, history_as_of=at)
            name = f"{PREFLIGHT_SESSION}-regular-preflight"
        elif args.opening_session is not None:
            report = audit_opening(root, args.opening_session, history_as_of=at)
            name = f"{args.opening_session}-full-opening"
        else:
            report = audit(root, args.session, history_as_of=at)
            name = str(args.session)
        if args.retain:
            if at is not None:
                stamp = f"{at:%Y%m%dT%H%M%S.%f}{at.nanosecond:03d}Z"
                name += f"-history-{stamp}"
            path = root / ARCHIVE / f"{name}.json"
            publish(checked_path(path), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
