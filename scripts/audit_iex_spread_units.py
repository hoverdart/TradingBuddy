"""Measure spread width in cents, midpoint basis points and dated ticks."""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

import observe_c3_late_iex_quotes as late
import observe_cta_symbol_file as cta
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
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-spread-units-v1")


@dataclass(frozen=True)
class Spread:
    cents: Decimal
    midpoint_bps: Decimal
    price_agrees_despite_size_conflict: bool
    from_earlier_second: bool
    penny_aligned: bool
    ticks: Decimal | None
    tick_status: str


def effective_ticks(bid, ask, increment):
    if increment is None:
        return None, "assignment_unavailable"
    if bid < 1:
        return None, "price_below_one_dollar"
    if bid % increment or ask % increment:
        return None, "price_off_assigned_grid"
    return (ask - bid) / increment, "measured"


def spread_samples(grid, increment=None):
    samples = []
    for state, books in grid.boundaries(price_only=True):
        status = state["status"]
        spread = None
        if status == "two_sided_quote":
            _, bid, _, _, ask, _ = next(iter(books))
            bid, ask = Decimal(bid), Decimal(ask)
            width = ask - bid
            ticks, tick_status = effective_ticks(bid, ask, increment)
            spread = Spread(
                cents=width * 100,
                midpoint_bps=20_000 * width / (ask + bid),
                price_agrees_despite_size_conflict=len(books) > 1,
                from_earlier_second=state["event_age_ns"] > SECOND.value,
                penny_aligned=(bid * 100) % 1 == (ask * 100) % 1 == 0,
                ticks=ticks,
                tick_status=tick_status,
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


def summarize_ticks(samples):
    measured = [spread for _, spread in samples if spread is not None]
    statuses = Counter(spread.tick_status for spread in measured)
    widths = Counter(spread.ticks for spread in measured if spread.ticks is not None)
    return {
        "tick_statuses_for_usable_quotes": dict(sorted(statuses.items())),
        "spread_width_counts_by_effective_ticks": {
            format(width.normalize(), "f"): count for width, count in sorted(widths.items())
        },
    }


def narrower(left, right, left_symbol, right_symbol):
    if left == right:
        return "tie"
    return left_symbol if left < right else right_symbol


def paired_spreads(samples, *, by_ticks=False):
    left, right = SYMBOLS
    pairs = 0
    both_current = 0
    opposite = 0
    widths = Counter()
    basis_points = Counter()
    for (_, first), (_, second) in zip(samples[left], samples[right], strict=True):
        if first is None or second is None:
            continue
        left_width, right_width = (
            (first.ticks, second.ticks) if by_ticks else (first.cents, second.cents)
        )
        if left_width is None or right_width is None:
            continue
        pairs += 1
        both_current += not (first.from_earlier_second or second.from_earlier_second)
        width_rank = narrower(left_width, right_width, left, right)
        bp_rank = narrower(first.midpoint_bps, second.midpoint_bps, left, right)
        widths[width_rank] += 1
        basis_points[bp_rank] += 1
        opposite += width_rank != bp_rank and "tie" not in (width_rank, bp_rank)
    width_key = "narrower_spread_by_effective_ticks" if by_ticks else "narrower_spread_by_cents"
    return {
        "paired_usable_boundaries": pairs,
        "paired_boundaries_with_both_events_in_current_second": both_current,
        width_key: dict(sorted(widths.items())),
        "narrower_spread_by_midpoint_bps": dict(sorted(basis_points.items())),
        "strictly_opposite_rankings": opposite,
    }


def compare_grids(grids, *, increments=None):
    samples = {
        symbol: spread_samples(grid, increments.get(symbol) if increments is not None else None)
        for symbol, grid in grids.items()
    }
    symbols = {symbol: summarize_samples(series) for symbol, series in samples.items()}
    result = {
        "symbols": symbols,
        "paired_spreads": paired_spreads(samples),
    }
    if increments is not None:
        for symbol, series in samples.items():
            symbols[symbol]["effective_tick_spreads"] = summarize_ticks(series)
        result["paired_effective_tick_spreads"] = paired_spreads(samples, by_ticks=True)
    return result


def opening_tick_reference(root, session, cutoff):
    calendar = schedule((session - timedelta(days=14)).isoformat(), session.isoformat())
    if len(calendar) < 2 or calendar.index[-1].date() != session:
        raise ValueError("Expected an opening on an exchange session")
    prior_session = calendar.index[-2].date()
    try:
        receipt = cta.audit(root, prior_session, cutoff)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        return {
            "status": "reference_unverified",
            "file_date_et": str(prior_session),
            "as_of_utc": cutoff.isoformat(),
            "diagnostic": str(error),
        }, {}
    status = receipt["status"]
    increments = {}
    if status == "verified" and receipt["intended_next_session_date_et"] != str(session):
        status = "session_unverified"
    if status == "verified":
        increments = {
            symbol: Decimal(record["minimum_quote_increment_usd"])
            for symbol, record in receipt["symbols"].items()
            if record["minimum_quote_increment_usd"] is not None
        }
        if len(increments) != len(SYMBOLS):
            status = "increments_incomplete"
    return {"status": status, "cta_reference": receipt}, increments


def audit_opening(root, session, *, as_of=None):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    start = pd.Timestamp(opening)
    cutoff = start + pd.Timedelta(minutes=MODEL_MINUTES)
    checked_at = as_of if as_of is not None else pd.Timestamp.now(tz="UTC")
    archive, reason = opening_quote_archive(root, session, deadline, checked_at)
    tick_reference, increments = opening_tick_reference(root, session, min(start, checked_at))
    report = {
        "scope": "iex_opening_quote_spread_units",
        "session_date_et": str(session),
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "feed": late.FEED,
        "effective_tick_reference": tick_reference,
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
        **compare_grids(capture_grids(frames, start, cutoff), increments=increments),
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
