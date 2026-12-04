"""Measure historical IEX SPY quote coverage before the two C3 checkpoints."""

import argparse
import json
from pathlib import Path

import pandas as pd
from audit_c3_mark_receipts import ARCHIVE, HALF_HOUR, MINUTE, SYMBOL
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import usable_quote
from compare_iex_opening_quotes import history_rows
from opening_quote_clock import LatestBook, boundary_state, event_books, price_only_state
from quote_update_cadence import quote_update_cadence

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule

REFERENCE_START = "2026-12-01"
REFERENCE_END = "2026-12-04"


def history_path(root, day, checkpoint):
    return root / ARCHIVE / day / "historical-iex-quotes" / f"{checkpoint}.json"


def checkpoint_cadence(rows, cutoff):
    start = cutoff - MINUTE
    candidates = []
    conflicts = 0
    latest = None
    for stamp, books in event_books(rows, start):
        latest = LatestBook(
            stamp.value, {key: (None, usable_quote(row)) for key, row in books.items()}
        )
        if len(books) == 1:
            (row,) = books.values()
            candidates.append((stamp, row))
        else:
            conflicts += 1
    cadence = quote_update_cadence(candidates, start, cutoff)
    full_book = boundary_state(latest, cutoff)
    return {
        "records": len(rows),
        "conflicting_timestamps": conflicts,
        "unambiguous_two_sided_timestamps": cadence["two_sided_updates"],
        "seconds_with_unambiguous_two_sided_update": cadence["seconds_with_two_sided_update"],
        "max_gap_including_window_edges_ms": cadence["longest_gap_milliseconds"],
        "latest_event": full_book,
        "latest_event_price_agreement": price_only_state(latest, full_book),
    }


def audit(root, client, started_at):
    days = {}
    for market in schedule(REFERENCE_START, REFERENCE_END).itertuples():
        day = market.Index.date().isoformat()
        checkpoints = {}
        for label, cutoff in (
            ("opening_end", market.open + HALF_HOUR),
            ("late_window_start", market.close - HALF_HOUR),
        ):
            timing = {"start_utc": (cutoff - MINUTE).isoformat(), "cutoff_utc": cutoff.isoformat()}
            if cutoff >= started_at:
                checkpoints[label] = {**timing, "status": "pending"}
                continue
            path = history_path(root, day, label)
            if _check(path, collection=True) != path:
                raise ValueError("Quote archive path contains a symlink")
            if client is None and not path.exists():
                checkpoints[label] = {**timing, "status": "not_observed"}
                continue
            rows, provenance = history_rows(path, SYMBOL, cutoff - MINUTE, cutoff, cutoff, client)
            checkpoints[label] = {
                **timing,
                "status": "observed",
                **checkpoint_cadence(rows, cutoff),
                "archive": provenance,
            }
        days[day] = checkpoints
    return {
        "scope": "c3_checkpoint_historical_quote_cadence",
        "symbol": SYMBOL,
        "feed": "iex",
        "clock": "market_event_time_only",
        "original_quote_receipt_times": "unobserved",
        "sessions": days,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect missing due quote windows")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing receipt archive")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(root, client, pd.Timestamp.now(tz="UTC"))
    except (OSError, RuntimeError, TypeError, KeyError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
