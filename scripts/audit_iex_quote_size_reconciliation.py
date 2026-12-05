"""Compare displayed sizes and equal-time book order across two IEX archives."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

import observe_c3_late_iex_quotes as late
import observe_cta_symbol_file as cta
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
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
from opening_quote_clock import BOOK_FIELDS
from probe_sector_quote_clock import checked_path
from reconcile_c3_late_quotes import historical_archive

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-quote-size-reconciliation-v1")


def books_by_time(records):
    grouped = defaultdict(list)
    for event, record in records:
        grouped[event].append(tuple(record[field] for field in BOOK_FIELDS))
    return grouped


def compare_books(stream, history, round_lot):
    timely, historical = books_by_time(stream), books_by_time(history)
    common = timely.keys() & historical.keys()
    counts = Counter()
    for event in common:
        live_rows, historical_rows = timely[event], historical[event]
        live_order = list(dict.fromkeys(live_rows))
        historical_order = list(dict.fromkeys(historical_rows))
        if set(live_order) == set(historical_order):
            counts["timestamps_with_identical_distinct_book_sets"] += 1
            if len(live_order) > 1:
                counts["timestamps_with_identical_conflicting_sets"] += 1
                counts["conflicting_sets_with_different_order"] += live_order != historical_order
            counts["timestamps_with_different_multiplicity"] += Counter(live_rows) != Counter(
                historical_rows
            )
        else:
            counts["timestamps_with_different_book_sets"] += 1
        if len(live_order) != 1 or len(historical_order) != 1:
            continue
        ((live_bx, live_bid, live_bs, live_ax, live_ask, live_as),) = live_order
        ((rest_bx, rest_bid, rest_bs, rest_ax, rest_ask, rest_as),) = historical_order
        if (
            (live_bx, live_ax, rest_bx, rest_ax) != ("V", "V", "V", "V")
            or (live_bid, live_ask) != (rest_bid, rest_ask)
            or not 0 < live_bid < live_ask
            or not all(
                type(size) is int and size > 0 for size in (live_bs, live_as, rest_bs, rest_as)
            )
        ):
            counts["ineligible_single_book_pairs"] += 1
            continue
        counts["matching_prices_with_eligible_size_pairs"] += 1
        counts["size_pairs_equal_without_scaling"] += (live_bs, live_as) == (rest_bs, rest_as)
        counts["size_pairs_equal_after_stream_lot_scaling"] += (
            live_bs * round_lot,
            live_as * round_lot,
        ) == (rest_bs, rest_as)
    return {
        "stream_quote_records": sum(map(len, timely.values())),
        "history_quote_records": sum(map(len, historical.values())),
        "shared_event_timestamps": len(common),
        "stream_only_event_timestamps": len(timely) - len(common),
        "history_only_event_timestamps": len(historical) - len(common),
        "counts": dict(sorted(counts.items())),
    }


def lot_reference(root, session):
    prior = schedule((session - timedelta(days=14)).isoformat(), str(session)).index[-2].date()
    report = cta.audit(root, prior, pd.Timestamp.now(tz="UTC"))
    if report["status"] != "verified" or report["intended_next_session_date_et"] != str(session):
        raise ValueError("Expected a verified dated CTA round-lot reference for the sample")
    return {
        "file_date_et": report["file_date_et"],
        "selected_filename": report["selected_filename"],
        "file_receipt_sha256": report["file_receipt_sha256"],
        "available_at_utc": report["available_at_utc"],
        "round_lot_shares": {
            symbol: value["round_lot_shares"] for symbol, value in report["symbols"].items()
        },
    }


def compare_window(start, cutoff, finished, records, sources, round_lots):
    report = {}
    for symbol, path in sources.items():
        rows, proof = history_rows(path, symbol, start, cutoff, finished, None, feed="iex")
        report[symbol] = {
            "historical_quote_receipt": proof,
            "round_lot_shares": round_lots[symbol],
            **compare_books(records[symbol], rows, round_lots[symbol]),
        }
    return report


def audit(root):
    session = PREFLIGHT_SESSION
    reference = lot_reference(root, session)
    round_lots = reference["round_lot_shares"]
    start = PREFLIGHT_START
    cutoff = start + pd.Timedelta(minutes=1)
    archive = checked_path(root / PREFLIGHT)
    frames, proof, finished, digest = verified_quote_capture(
        archive,
        session,
        start.to_pydatetime(),
        PREFLIGHT_DEADLINE.to_pydatetime(),
        1,
        preflight=True,
    )
    by_symbol = {symbol: [] for symbol in SYMBOLS}
    for symbol, event, row, _ in stream_rows(frames, start, cutoff, received_through=cutoff):
        by_symbol[symbol].append((event, row))
    morning = {
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "stream_available_at_utc": finished.isoformat(),
        "stream_frames_sha256": proof["quote_observations"]["frames_sha256"],
        "stream_verification_sha256": digest,
        "symbols": compare_window(
            start,
            cutoff,
            finished,
            by_symbol,
            {symbol: archive / "same-feed-history" / f"{symbol}.json" for symbol in SYMBOLS},
            round_lots,
        ),
    }
    start, cutoff = map(pd.Timestamp, late.bounds(session))
    attempt = checked_path(root / late.ARCHIVE / str(session) / "late-stream-v1")
    proof, records = late.read_window(attempt, session, start, cutoff)
    if proof["transport_status"] != "verified" or proof["in_window_event_after_receipt_conflicts"]:
        raise ValueError("Expected the verified afternoon IEX receipt window")
    afternoon = {
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "stream_available_at_utc": proof["finished_at_utc"],
        "stream_frames_sha256": proof["frames_sha256"],
        "symbols": compare_window(
            start,
            cutoff,
            cutoff,
            {late.SYMBOL: [(event, row) for event, row, at in records if at <= cutoff]},
            {late.SYMBOL: historical_archive(root, session)},
            round_lots,
        ),
    }
    windows = [morning, afternoon]
    available = [
        pd.Timestamp(reference["available_at_utc"]),
        *(pd.Timestamp(window["stream_available_at_utc"]) for window in windows),
        *(
            pd.Timestamp(symbol["historical_quote_receipt"]["page_receipts_utc"][-1])
            for window in windows
            for symbol in window["symbols"].values()
        ),
    ]
    return {
        "scope": "iex_live_and_historical_same_event_book_comparison",
        "feed": "iex",
        "session_date_et": str(session),
        "evidence_available_at_utc": max(available).isoformat(),
        "retrospective_cta_round_lot_reference": reference,
        "windows": windows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private quote archive")
        report = audit(root)
        if args.retain:
            publish(checked_path(root / ARCHIVE / f"{PREFLIGHT_SESSION}.json"), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
