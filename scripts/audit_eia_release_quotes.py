"""Measure historical quote coverage at fixed EIA and comparison clocks."""

import argparse
import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from statistics import median

import audit_eia_crude_inventory as inventory
import pandas as pd
from audit_fomc_historical_quotes import WINDOW, window_metrics
from check_forward_coverage import DEFAULT_ROOT
from compare_iex_opening_quotes import history_rows
from opening_receipt_publication import checked

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/eia-release-quote-coverage-v1")
SYMBOLS = ("XLE", "SPY")
FEEDS = ("sip", "iex")
HISTORICAL_DELAY = timedelta(minutes=15)


def paired_marks(coverage):
    editions = coverage["editions"]
    if (
        len(editions) != coverage["expected_editions"]
        or coverage["verified_editions"] != len(editions)
        or coverage["unexpected_archive_release_dates"]
        or not editions
    ):
        raise ValueError("Pairing requires the verified EIA edition calendar")
    marks = {}
    for label, edition in editions.items():
        day = date.fromisoformat(label)
        mark = pd.Timestamp(edition["scheduled_release_utc"])
        if edition["status"] != "verified" or mark.tz_convert(inventory.EASTERN).date() != day:
            raise ValueError(f"EIA edition and scheduled release disagree for {day}")
        marks[day] = mark
    yield from match_release_marks(marks)


def match_release_marks(marks):
    first, last = min(marks), max(marks)
    market = schedule(str(first - timedelta(days=7)), str(last))
    regular = market[market.close - market.open == timedelta(hours=6, minutes=30)]
    regular_days = {index.date(): row for index, row in regular.iterrows()}
    non_release = sorted(day for day in regular_days if day not in marks)
    for day, mark in sorted(marks.items()):
        possible = [candidate for candidate in non_release if candidate < day]
        if not possible:
            raise ValueError(f"No preceding full non-release session for {day}")
        comparison = possible[-1]
        reference_mark = (
            (
                mark.tz_convert(inventory.EASTERN).tz_localize(None)
                + pd.Timedelta(days=(comparison - day).days)
            )
            .tz_localize(inventory.EASTERN)
            .tz_convert("UTC")
        )
        pair = {"release": (day, mark), "comparison": (comparison, reference_mark)}
        for session, clock in pair.values():
            if session not in regular_days:
                raise ValueError(f"Expected a full regular NYSE session on {session}")
            bounds = regular_days[session]
            if not bounds.open <= clock - WINDOW < clock + WINDOW <= bounds.close:
                raise ValueError(f"Quote context is outside the regular NYSE session on {session}")
        yield pair


def read_window(root, day, mark, client, checked_at, *, feed):
    start, end = mark - WINDOW, mark + WINDOW
    historical_ready = end + HISTORICAL_DELAY if feed == "sip" else end
    if checked_at <= historical_ready:
        raise ValueError("Historical coverage requires a completed and published quote window")
    observations = {}
    for symbol in SYMBOLS:
        path = checked(root / ARCHIVE / feed / str(day) / f"{mark:%H%M}-{symbol}.json")
        if client is None and not path.is_file():
            observations[symbol] = {"status": "unavailable", "reason": "missing_archive"}
            continue
        try:
            rows, source = history_rows(
                path, symbol, start, end, historical_ready, client, feed=feed
            )
            observations[symbol] = {
                "status": "observed" if rows else "empty",
                **window_metrics(rows, mark, feed=feed),
                "archive": source,
            }
        except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
            observations[symbol] = {"status": "unavailable", "reason": str(error)}
    return {
        "session_date_et": day.isoformat(),
        "mark_utc": mark.isoformat(),
        "start_utc_inclusive": start.isoformat(),
        "end_utc_exclusive": end.isoformat(),
        "symbols": observations,
    }


def summarize_pairs(pairs):
    summary = {}
    for symbol in SYMBOLS:
        paired_spreads = []
        windows = {
            role: {side: [] for side in ("before", "after")} for role in ("release", "comparison")
        }
        counts = {"observed": 0, "empty": 0, "unavailable": 0}
        for pair in pairs:
            values = {}
            for role, market in pair.items():
                row = market["symbols"][symbol]
                counts[row["status"]] += 1
                for side in ("before", "after"):
                    spread = row.get(side, {}).get("spread_sampling", {})
                    point = spread.get("median_by_second_bps")
                    windows[role][side].append((point, spread.get("sampled_seconds", 0)))
                    values[role, side] = point
            if all(value is not None for value in values.values()):
                paired_spreads.append(
                    (values["release", "after"] - values["release", "before"])
                    - (values["comparison", "after"] - values["comparison", "before"])
                )
        by_window = {}
        for role, sides in windows.items():
            by_window[role] = {}
            for side, rows in sides.items():
                spreads = [point for point, _ in rows if point is not None]
                by_window[role][side] = {
                    "windows_with_spread_samples": len(spreads),
                    "median_sampled_seconds": median(seconds for _, seconds in rows),
                    "median_of_window_spread_medians_bps": round(median(spreads), 6)
                    if spreads
                    else None,
                }
        summary[symbol] = {
            "archives_by_status": counts,
            "windows": by_window,
            "pairs_with_all_four_spread_samples": len(paired_spreads),
            "median_release_minus_comparison_spread_change_bps": (
                round(median(paired_spreads), 6) if paired_spreads else None
            ),
        }
    return summary


def audit(root, coverage, client, checked_at, *, feed):
    pairs = [
        {
            role: read_window(root, day, mark, client, checked_at, feed=feed)
            for role, (day, mark) in marks.items()
        }
        for marks in paired_marks(coverage)
    ]
    return {
        "scope": "eia_scheduled_release_quote_coverage_v1",
        "feed": feed,
        "clock": "market_event_time_only",
        "original_market_quote_receipt_times": "unobserved",
        "reference_rule": "preceding full non-release NYSE session at the same Eastern clock",
        "eia_coverage_sha256": sha256((json.dumps(coverage, indent=2) + "\n").encode()).hexdigest(),
        "pairs": pairs,
        "summary": summarize_pairs(pairs),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eia-archive", required=True, type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--feed", choices=FEEDS, required=True)
    parser.add_argument(
        "--fetch", action="store_true", help="Collect missing historical quote windows"
    )
    args = parser.parse_args()
    try:
        root = checked(_check(args.root, collection=True))
        eia = checked(args.eia_archive.expanduser().absolute())
        coverage = inventory.audit(eia, fetch=False)
        client = HistoricalReceiptClient(Credentials.from_environment()) if args.fetch else None
        report = audit(root, coverage, client, pd.Timestamp.now(tz="UTC"), feed=args.feed)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    if any(item["archives_by_status"]["unavailable"] for item in report["summary"].values()):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
