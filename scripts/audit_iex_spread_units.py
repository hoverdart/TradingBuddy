"""Measure spread width in cents and basis points on verified IEX receipts."""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median

import observe_c3_late_iex_quotes as late
import pandas as pd
from audit_iex_queue_coverage import SECOND, capture_grids, opening_quote_archive, receipt_grid
from check_forward_coverage import DEFAULT_ROOT
from compare_iex_opening_quotes import (
    PREFLIGHT,
    PREFLIGHT_DEADLINE,
    PREFLIGHT_SESSION,
    PREFLIGHT_START,
    SYMBOLS,
    verified_quote_capture,
)
from probe_alpaca_stream import MODEL_MINUTES, opening_bounds
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-spread-units-v1")


@dataclass(frozen=True)
class Spread:
    cents: Decimal
    midpoint_bps: Decimal
    price_agrees_despite_size_conflict: bool
    from_earlier_second: bool
    penny_aligned: bool


def spread_samples(grid):
    samples = []
    for state, books in grid.boundaries(price_only=True):
        status = state["status"]
        spread = None
        if status == "two_sided_quote":
            _, bid, _, _, ask, _ = next(iter(books))
            bid, ask = Decimal(bid), Decimal(ask)
            width = ask - bid
            spread = Spread(
                cents=width * 100,
                midpoint_bps=20_000 * width / (ask + bid),
                price_agrees_despite_size_conflict=len(books) > 1,
                from_earlier_second=state["event_age_ns"] > SECOND.value,
                penny_aligned=(bid * 100) % 1 == (ask * 100) % 1 == 0,
            )
        samples.append((status, spread))
    return samples


def summarize_samples(samples):
    statuses = Counter(status for status, _ in samples)
    measured = [spread for _, spread in samples if spread is not None]
    widths = Counter(spread.cents for spread in measured)
    return {
        "boundary_statuses": dict(sorted(statuses.items())),
        "price_agreements_despite_full_book_conflicts": sum(
            spread.price_agrees_despite_size_conflict for spread in measured
        ),
        "measured_boundaries_carried_from_an_earlier_second": sum(
            spread.from_earlier_second for spread in measured
        ),
        "measured_boundaries_with_both_prices_on_penny_grid": sum(
            spread.penny_aligned for spread in measured
        ),
        "spread_width_counts_by_cents": {
            format(width.normalize(), "f"): count for width, count in sorted(widths.items())
        },
        "median_midpoint_spread_bps": (
            str(round(median(spread.midpoint_bps for spread in measured), 6)) if measured else None
        ),
    }


def summarize_spreads(grid):
    return summarize_samples(spread_samples(grid))


def narrower(left, right, left_symbol, right_symbol):
    if left == right:
        return "tie"
    return left_symbol if left < right else right_symbol


def paired_spreads(samples):
    left, right = SYMBOLS
    pairs = 0
    both_current = 0
    opposite = 0
    cents = Counter()
    basis_points = Counter()
    for (_, first), (_, second) in zip(samples[left], samples[right], strict=True):
        if first is None or second is None:
            continue
        pairs += 1
        both_current += not (first.from_earlier_second or second.from_earlier_second)
        cent_rank = narrower(first.cents, second.cents, left, right)
        bp_rank = narrower(first.midpoint_bps, second.midpoint_bps, left, right)
        cents[cent_rank] += 1
        basis_points[bp_rank] += 1
        opposite += cent_rank != bp_rank and "tie" not in (cent_rank, bp_rank)
    return {
        "paired_usable_boundaries": pairs,
        "paired_boundaries_with_both_events_in_current_second": both_current,
        "narrower_spread_by_cents": dict(sorted(cents.items())),
        "narrower_spread_by_midpoint_bps": dict(sorted(basis_points.items())),
        "strictly_opposite_rankings": opposite,
    }


def compare_grids(grids):
    samples = {symbol: spread_samples(grid) for symbol, grid in grids.items()}
    return {
        "symbols": {symbol: summarize_samples(series) for symbol, series in samples.items()},
        "paired_spreads": paired_spreads(samples),
    }


def audit_opening(root, session, *, as_of=None):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    start = pd.Timestamp(opening)
    cutoff = start + pd.Timedelta(minutes=MODEL_MINUTES)
    checked_at = as_of if as_of is not None else pd.Timestamp.now(tz="UTC")
    archive, reason = opening_quote_archive(root, session, deadline, checked_at)
    report = {
        "scope": "iex_opening_quote_spread_units",
        "session_date_et": str(session),
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "feed": late.FEED,
    }
    if reason is not None:
        return {**report, "status": reason}
    frames, verification, finished, verification_hash = verified_quote_capture(
        archive, session, opening, deadline, MODEL_MINUTES, preflight=False
    )
    if finished > checked_at:
        return {**report, "status": "pending"}
    return {
        **report,
        "status": "verified",
        "archive_available_at_utc": finished.isoformat(),
        "frames_sha256": verification["quote_observations"]["frames_sha256"],
        "stream_verification_sha256": verification_hash,
        **compare_grids(capture_grids(frames, start, cutoff)),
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
                **compare_grids(capture_grids(frames, start, cutoff)),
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
    parser.add_argument("--opening-session", type=date.fromisoformat)
    parser.add_argument("--retain", action="store_true", help="Save verified observations")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing IEX receipt archive")
        report = audit_opening(root, args.opening_session) if args.opening_session else audit(root)
        if args.retain:
            if args.opening_session is None:
                publish(checked_path(root / ARCHIVE / f"{PREFLIGHT_SESSION}-pilot.json"), report)
            elif report["status"] == "verified":
                publish(
                    checked_path(root / ARCHIVE / f"{args.opening_session}-full-opening.json"),
                    report,
                )
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
