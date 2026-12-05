"""Recheck the frozen IEX gap under equivalent requests and across session dates."""

import argparse
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_iex_dst_bar_coverage import approved_calendar
from audit_iex_gap_bar_timeframes import (
    ARCHIVE,
    FEEDS,
    NEW_YORK,
    bar_coverage,
    bar_request,
    eastern_day_bounds,
    read_bar_window,
    read_instrument_screen,
)
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import positive
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

SOURCE = "opening-gap-bar-timeframe-screen.json"
SOURCE_RECEIPTS = "opening-gap-bar-timeframes-screen"
SOURCE_SHA256 = "03c4441a0f8b5728cf32ecb5f03e906c082580349b8717ceb80e85e17b11b7b2"
OUTPUT = "iex-gap-request-shapes-v1"
ONE_MINUTE = pd.Timedelta(minutes=1)


def retained_minutes(archive, day, feed, symbols, source):
    start, end = eastern_day_bounds(day)
    path = archive / SOURCE_RECEIPTS / day / f"1Min-all-hours-{feed}.json"
    request = bar_request(feed, "1Min", start, end, symbols)
    rows, receipt = read_bar_window(
        path, request, end, None, expected_sha256=source["archive_sha256"]
    )
    if any(source[key] != value for key, value in receipt.items()):
        raise ValueError("Source bar metadata did not reproduce from the retained response")
    return rows


def compare_minutes(baseline, observed):
    original = {stamp: positive(row["v"]) for stamp, row in baseline}
    repeated = {stamp: positive(row["v"]) for stamp, row in observed}
    if len(original) != len(baseline) or len(repeated) != len(observed):
        raise ValueError("Duplicate minute in the bar coverage comparison")
    return {
        "original_records": len(original),
        "recheck_records": len(repeated),
        "original_only_minutes": len(original.keys() - repeated.keys()),
        "recheck_only_minutes": len(repeated.keys() - original.keys()),
        "positive_volume_status_changes": sum(
            original[stamp] != repeated[stamp] for stamp in original.keys() & repeated.keys()
        ),
    }


def read_span(archive, feed, timeframe, start, end, symbols, client):
    request = bar_request(feed, timeframe, start, end, symbols) | {"limit": 1000}
    path = archive / OUTPUT / f"combined-{timeframe}-{feed}.json"
    rows, receipt = read_bar_window(path, request, end, client)
    freq = {"1Min": "min", "1Hour": "h"}[timeframe]
    grid = pd.date_range(start, end, freq=freq, inclusive="left")
    by_session = defaultdict(lambda: defaultdict(list))
    for symbol in symbols:
        bar_coverage(rows[symbol], grid)
        for stamp, row in rows[symbol]:
            day = stamp.tz_convert(NEW_YORK).date().isoformat()
            by_session[day][symbol].append((stamp, row))
    return by_session, receipt


def opening_variants(archive, feed, day, start, symbols, baseline, client):
    end = start + ONE_MINUTE
    request = bar_request(feed, "1Min", start, end, symbols)
    variants = {
        "utc": request,
        "eastern_offset": request
        | {
            key: pd.Timestamp(request[key]).tz_convert(NEW_YORK).isoformat()
            for key in ("start", "end")
        },
        "mapped_as_of_session": request | {"asof": day},
    }
    result = {}
    for name, parameters in variants.items():
        path = archive / OUTPUT / f"opening-{name}-{feed}.json"
        rows, receipt = read_bar_window(path, parameters, end, client)
        matches = {}
        for symbol in symbols:
            bar_coverage(rows[symbol], pd.DatetimeIndex([start]))
            original = [(stamp, row) for stamp, row in baseline[symbol] if stamp == start]
            matches[symbol] = compare_minutes(original, rows[symbol])
        result[name] = {**receipt, "symbols": matches}
    return result


def audit(repo, archive, client=None):
    raw = checked_path(archive / SOURCE).read_bytes()
    if sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("Expected the bound coverage report for the frozen screen")
    source = json.loads(raw)
    symbols, screen = read_instrument_screen(
        checked_path(repo / "configs/instrument_screen_v0.yaml")
    )
    if source["instrument_screen"] != screen:
        raise ValueError("Coverage report used a different instrument screen")
    calendar, approval_hash = approved_calendar(repo)
    days = sorted(source["sessions"])
    gap = source["gap_session_et"]
    approved = calendar.loc[days[0] : days[-1]]
    if list(approved.index.strftime("%Y-%m-%d")) != days or len(days) != 3 or days[1] != gap:
        raise ValueError("Expected the approved gap session and its two immediate controls")
    start, _ = eastern_day_bounds(days[0])
    _, end = eastern_day_bounds(days[-1])

    feeds = {}
    for feed in FEEDS:
        baseline = {
            day: retained_minutes(
                archive, day, feed, symbols, source["sessions"][day]["1Min_all_hours"][feed]
            )
            for day in days
        }
        minutes, minute_receipt = read_span(archive, feed, "1Min", start, end, symbols, client)
        hours, hour_receipt = read_span(archive, feed, "1Hour", start, end, symbols, client)
        if (minutes.keys() | hours.keys()) - set(days):
            raise ValueError(
                "Unexpected historical bar outside the three approved Eastern sessions"
            )
        feeds[feed] = {
            "combined_minute_receipt": minute_receipt,
            "combined_hour_receipt": hour_receipt,
            "by_session_et": {
                day: {
                    symbol: {
                        **compare_minutes(baseline[day][symbol], minutes[day][symbol]),
                        "positive_volume_hour_bars": sum(
                            positive(row["v"]) for _, row in hours[day][symbol]
                        ),
                    }
                    for symbol in symbols
                }
                for day in days
            },
            "opening_variants": opening_variants(
                archive, feed, gap, approved.loc[gap, "open"], symbols, baseline[gap], client
            ),
        }
    return {
        "scope": "historical_iex_gap_bar_coverage_by_request_shape",
        "gap_session_et": gap,
        "source_coverage_sha256": SOURCE_SHA256,
        "experiment_config_sha256": approval_hash,
        "screen_universe": screen,
        "feeds": feeds,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect absent scoped bar responses")
    args = parser.parse_args()
    try:
        archive = checked_path(_check(args.root, collection=True) / ARCHIVE)
        repo = Path(__file__).resolve().parents[1]
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(repo, archive, client)
        publish(checked_path(archive / OUTPUT / "coverage.json"), report)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
