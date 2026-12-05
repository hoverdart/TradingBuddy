"""Measure spread width in cents and basis points on verified December 4 IEX receipts."""

import argparse
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median

import observe_c3_late_iex_quotes as late
import pandas as pd
from audit_iex_queue_coverage import SECOND, ReceiptGrid, receipt_grid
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


def summarize_spreads(grid):
    statuses = Counter()
    widths = Counter()
    basis_points = []
    price_agreements = carried = penny_aligned = 0
    for state, books in grid.boundaries(price_only=True):
        statuses[state["status"]] += 1
        if state["status"] != "two_sided_quote":
            continue
        _, bid, _, _, ask, _ = next(iter(books))
        bid, ask = Decimal(bid), Decimal(ask)
        width_cents = (ask - bid) * 100
        widths[width_cents] += 1
        basis_points.append(20_000 * (ask - bid) / (ask + bid))
        price_agreements += len(books) > 1
        carried += state["event_age_ns"] > SECOND.value
        penny_aligned += (bid * 100) % 1 == (ask * 100) % 1 == 0
    return {
        "boundary_statuses": dict(sorted(statuses.items())),
        "price_agreements_despite_full_book_conflicts": price_agreements,
        "measured_boundaries_carried_from_an_earlier_second": carried,
        "measured_boundaries_with_both_prices_on_penny_grid": penny_aligned,
        "spread_width_counts_by_cents": {
            format(width.normalize(), "f"): count for width, count in sorted(widths.items())
        },
        "median_midpoint_spread_bps": str(round(median(basis_points), 6)) if basis_points else None,
    }


def audit(root):
    session = PREFLIGHT_SESSION
    start = PREFLIGHT_START
    cutoff = start + pd.Timedelta(minutes=1)
    frames, verification, finished, _ = verified_quote_capture(
        checked_path(root / PREFLIGHT),
        session,
        start.to_pydatetime(),
        PREFLIGHT_DEADLINE.to_pydatetime(),
        1,
        preflight=True,
    )
    grids = {symbol: ReceiptGrid(start, cutoff) for symbol in SYMBOLS}
    for symbol, event, row, received in stream_rows(frames, start, cutoff):
        grids[symbol].add(event, row, received)

    late_start, late_cutoff = (pd.Timestamp(stamp) for stamp in late.bounds(session))
    late_path = checked_path(root / late.ARCHIVE / str(session) / "late-stream-v1")
    late_proof, records = late.read_window(late_path, session, late_start, late_cutoff)
    if (
        late_proof["transport_status"] != "verified"
        or late_proof["in_window_event_after_receipt_conflicts"]
    ):
        raise ValueError("Spread analysis requires a verified late IEX receipt window")

    return {
        "session_date_et": str(session),
        "feed": late.FEED,
        "windows": [
            {
                "start_utc": start.isoformat(),
                "cutoff_utc": cutoff.isoformat(),
                "archive_available_at_utc": finished.isoformat(),
                "frames_sha256": verification["quote_observations"]["frames_sha256"],
                "symbols": {symbol: summarize_spreads(grid) for symbol, grid in grids.items()},
            },
            {
                "start_utc": late_proof["start_utc"],
                "cutoff_utc": late_proof["cutoff_utc"],
                "archive_available_at_utc": late_proof["finished_at_utc"],
                "frames_sha256": late_proof["frames_sha256"],
                "symbols": {
                    late.SYMBOL: summarize_spreads(receipt_grid(records, late_start, late_cutoff))
                },
            },
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    print(json.dumps(audit(args.root), indent=2))


if __name__ == "__main__":
    main()
