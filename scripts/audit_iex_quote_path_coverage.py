"""Count visible IEX quote paths on a fixed second grid without scoring a feature."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

import observe_c3_late_iex_quotes as late
import pandas as pd
from audit_iex_queue_coverage import opening_quote_archive
from audit_iex_quote_order import usable_book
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
from opening_quote_clock import BOOK_FIELDS, LatestBook, later_book
from probe_alpaca_stream import MODEL_MINUTES, opening_bounds
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-quote-path-coverage-v1")
SECOND = pd.Timedelta(seconds=1)


def has_fixed_prices(*groups):
    return len({(bx, bp, ax, ap) for group in groups for bx, bp, _, ax, ap, _ in group}) == 1


def size_only_tie_is_invariant(previous, tied, following):
    if not has_fixed_prices(tied):
        return False
    _, bid, _, _, ask, _ = next(iter(tied))
    neighbors = (*previous, *following)
    bid_size_constant = len({terms[2] for terms in tied}) == 1
    ask_size_constant = len({terms[5] for terms in tied}) == 1
    return (bid_size_constant or all(bid >= terms[1] for terms in neighbors)) and (
        ask_size_constant or all(ask <= terms[4] for terms in neighbors)
    )


def ties_resolved(carry, current, resolves):
    if len(carry.books) != 1 or not current:
        return False
    ordered = [carry, *(current[event] for event in sorted(current))]
    if len(ordered[-1].books) != 1:
        return False
    return all(
        len(book.books) == 1 or resolves(previous.books, book.books, following.books)
        for previous, book, following in zip(ordered, ordered[1:], ordered[2:], strict=False)
    )


def path_coverage(records, start, end, *, count_fixed_price_ties=False, count_size_only_ties=False):
    if start >= end or (end - start) % SECOND:
        raise ValueError("Expected a positive whole-second quote window")
    incoming = iter(sorted(records, key=lambda record: record[2]))
    pending = next(incoming, None)
    carry = None
    current = {}
    counts = Counter()
    tie_checks = {}
    if count_fixed_price_ties:
        tie_checks["seconds_with_path_or_bracketed_fixed_price_ties"] = has_fixed_prices
    if count_size_only_ties:
        tie_checks["seconds_with_path_or_resolved_size_only_ties"] = size_only_tie_is_invariant
    for cutoff in pd.date_range(start, end, freq=SECOND, inclusive="right"):
        left = cutoff - SECOND
        while pending is not None and pending[2] <= cutoff:
            event, row, received = pending
            if not start <= event < end or event > received:
                raise ValueError("IEX quote event or receipt clock is invalid")
            terms = tuple(row.get(field) for field in BOOK_FIELDS)
            book = LatestBook(event.value, {terms: (received, usable_book(row))})
            if event < left:
                carry = later_book(carry, book)
            else:
                current[event] = later_book(current.get(event), book)
            pending = next(incoming, None)

        # Market time is half-open. A quote stamped at the right edge belongs
        # to the next interval even if its receipt is already visible.
        at_edge = current.pop(cutoff, None)
        latest = current[max(current)] if current else carry
        missing_seed = carry is None
        has_conflict = any(len(book.books) > 1 for book in current.values())
        has_unusable = any(
            not all(usable for _, usable in book.books.values()) for book in current.values()
        )
        seed_conflict = carry is not None and len(carry.books) > 1
        seed_unusable = carry is not None and not all(usable for _, usable in carry.books.values())

        counts["seconds"] += 1
        counts["seconds_without_visible_seed"] += missing_seed
        counts["seconds_without_visible_update"] += not current
        counts["seconds_with_conflicting_seed"] += seed_conflict
        counts["seconds_with_unusable_seed"] += seed_unusable
        counts["seconds_with_conflicting_update"] += has_conflict
        counts["seconds_with_unusable_update"] += has_unusable
        counts["seconds_with_unambiguous_latest_book"] += (
            latest is not None
            and len(latest.books) == 1
            and all(usable for _, usable in latest.books.values())
        )
        usable_path = bool(current) and not (
            missing_seed or seed_conflict or seed_unusable or has_unusable
        )
        counts["seconds_with_unambiguous_path"] += usable_path and not has_conflict
        for label, resolves in tie_checks.items():
            counts[label] += usable_path and (
                not has_conflict or ties_resolved(carry, current, resolves)
            )
        carry = latest
        current = {} if at_edge is None else {cutoff: at_edge}
    return dict(sorted(counts.items()))


def inspect_window(
    archive, session, opening, deadline, minutes, *, preflight, checked_at, **options
):
    frames, proof, finished, digest = verified_quote_capture(
        archive, session, opening, deadline, minutes, preflight=preflight
    )
    if finished > checked_at:
        return {"status": "pending"}
    start = pd.Timestamp(opening)
    end = start + pd.Timedelta(minutes=minutes)
    by_symbol = {symbol: [] for symbol in SYMBOLS}
    for symbol, event, row, received in stream_rows(frames, start, end, received_through=end):
        by_symbol[symbol].append((event, row, received))
    return {
        "start_utc": start.isoformat(),
        "cutoff_utc": end.isoformat(),
        "archive_available_at_utc": finished.isoformat(),
        "frames_sha256": proof["quote_observations"]["frames_sha256"],
        "stream_verification_sha256": digest,
        "symbols": {
            symbol: path_coverage(records, start, end, **options)
            for symbol, records in by_symbol.items()
        },
    }


def audit(root, **options):
    session = PREFLIGHT_SESSION
    checked_at = pd.Timestamp.now(tz="UTC")
    morning = inspect_window(
        checked_path(root / PREFLIGHT),
        session,
        PREFLIGHT_START.to_pydatetime(),
        PREFLIGHT_DEADLINE.to_pydatetime(),
        1,
        preflight=True,
        checked_at=checked_at,
        **options,
    )
    if not morning.get("symbols"):
        raise ValueError("Expected the verified late-morning IEX receipt window")
    start, end = map(pd.Timestamp, late.bounds(session))
    attempt = checked_path(root / late.ARCHIVE / str(session) / "late-stream-v1")
    proof, records = late.read_window(attempt, session, start, end)
    if proof["transport_status"] != "verified" or proof["in_window_event_after_receipt_conflicts"]:
        raise ValueError("Expected the verified afternoon IEX receipt window")
    afternoon = {
        "start_utc": start.isoformat(),
        "cutoff_utc": end.isoformat(),
        "archive_available_at_utc": proof["finished_at_utc"],
        "frames_sha256": proof["frames_sha256"],
        "symbols": {late.SYMBOL: path_coverage(records, start, end, **options)},
    }
    return {
        "scope": "iex_receipt_visible_one_second_quote_path_coverage",
        "feed": "iex",
        "session_date_et": str(session),
        "windows": [morning, afternoon],
    }


def audit_opening(root, session, *, as_of=None, **options):
    checked_at = as_of if as_of is not None else pd.Timestamp.now(tz="UTC")
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    archive, reason = opening_quote_archive(root, session, deadline, checked_at)
    report = {
        "scope": "iex_receipt_visible_one_second_opening_quote_path_coverage",
        "feed": "iex",
        "session_date_et": str(session),
    }
    if reason is not None:
        return {**report, "status": reason}
    window = inspect_window(
        archive,
        session,
        opening,
        deadline,
        MODEL_MINUTES,
        preflight=False,
        checked_at=checked_at,
        **options,
    )
    if "status" in window:
        return {**report, **window}
    return {**report, "status": "verified", "windows": [window]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--opening-session", type=date.fromisoformat)
    parser.add_argument("--count-fixed-price-ties", action="store_true")
    parser.add_argument(
        "--count-size-only-ties", action="store_true", help="Also report both tie coverage checks"
    )
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private quote archive")
        options = {
            "count_fixed_price_ties": args.count_fixed_price_ties or args.count_size_only_ties,
            "count_size_only_ties": args.count_size_only_ties,
        }
        if args.opening_session is None:
            report = audit(root, **options)
            window = ""
        else:
            report = audit_opening(root, args.opening_session, **options)
            window = "-opening"
        if args.retain and report.get("status", "verified") == "verified":
            ties = ""
            if args.count_size_only_ties:
                ties = "-size-only-ties"
            elif args.count_fixed_price_ties:
                ties = "-fixed-price-ties"
            name = f"{report['session_date_et']}{window}{ties}.json"
            publish(checked_path(root / ARCHIVE / name), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
