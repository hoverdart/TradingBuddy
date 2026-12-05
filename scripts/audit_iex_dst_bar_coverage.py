"""Compare bar coverage around every clock change on the approved NYSE calendar."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_iex_gap_bar_timeframes import (
    ARCHIVE,
    FEEDS,
    NEW_YORK,
    eastern_day_bounds,
    read_instrument_screen,
    read_timeframe,
    timeframe_window,
)
from audit_iex_gap_session_quote_grid import read_bar_gap_case
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

SPLITS = ("exploration", "validation")
DIAGNOSTIC = "opening-gap-clock-transition-v1"


def approved_calendar(repo):
    config = checked_path(repo / "configs" / "experiment_v0.yaml")
    approval = read_config(checked_path(repo / "configs" / "replay_approval_v1.yaml"))
    config_hash = sha256(config.read_bytes()).hexdigest()
    if approval["approved_splits"] != list(SPLITS) or config_hash != approval["experiment_sha256"]:
        raise ValueError("Expected the frozen exploration and validation calendar")
    bounds = read_config(config)["date_splits"]
    calendar = pd.concat([schedule(**bounds[split]) for split in SPLITS])
    if calendar.empty or not calendar.index.is_unique or not calendar.index.is_monotonic_increasing:
        raise ValueError("Approved exchange calendar is incomplete or unordered")
    return calendar, config_hash


def transition_cases(calendar):
    rows = list(calendar.itertuples())
    offsets = [row.open.tz_convert(NEW_YORK).utcoffset() for row in rows]
    cases = {}
    for index, (before, after) in enumerate(zip(offsets, offsets[1:], strict=False), start=1):
        if before == after:
            continue
        day = rows[index].Index.date().isoformat()
        cases[day] = {
            name: row
            for name, row in zip(
                ("before", "first_with_new_offset", "after"),
                rows[index - 1 : index + 2],
                strict=False,
            )
        }
    return cases


def inspect_day(session, symbols, raw_archive, client):
    day = session.Index.date().isoformat()
    start, end = eastern_day_bounds(day)
    minute_grid = pd.date_range(start, end, freq="min", inclusive="left")
    daily_start, daily_end, daily_grid = timeframe_window(day, session, "1Day")
    return {
        "session_date_et": day,
        "regular_open_utc": session.open.isoformat(),
        "regular_close_utc": session.close.isoformat(),
        "expected_regular_minutes": (session.close - session.open) // pd.Timedelta(minutes=1),
        "1Min_all_hours": {
            feed: read_timeframe(
                raw_archive / f"1Min-all-hours-{feed}.json",
                feed,
                "1Min",
                start,
                end,
                minute_grid,
                client,
                regular_session=session,
                symbols=symbols,
            )
            for feed in FEEDS
        },
        "1Day": {
            feed: read_timeframe(
                raw_archive / f"1Day-{feed}.json",
                feed,
                "1Day",
                daily_start,
                daily_end,
                daily_grid,
                client,
                symbols=symbols,
            )
            for feed in FEEDS
        },
    }


def audit(repo, archive, client=None):
    calendar, config_hash = approved_calendar(repo)
    symbols, universe = read_instrument_screen(
        checked_path(repo / "configs" / "instrument_screen_v0.yaml")
    )
    original_case = read_bar_gap_case(archive)
    cases = transition_cases(calendar)
    if original_case["gap_session_et"] not in cases:
        raise ValueError("Original IEX gap is outside the approved clock-transition grid")
    results = {}
    for day, controls in cases.items():
        results[day] = {}
        for position, session in controls.items():
            session_date = session.Index.date().isoformat()
            reused = session_date in original_case["sessions"]
            directory = "opening-gap-bar-timeframes-screen" if reused else DIAGNOSTIC
            raw_archive = checked_path(archive / directory / session_date)
            results[day][position] = {
                "archive": directory,
                **inspect_day(session, symbols, raw_archive, None if reused else client),
            }
    return {
        "scope": "historical_clock_transition_bar_coverage_only",
        "gap_session_et": original_case["gap_session_et"],
        "experiment_config_sha256": config_hash,
        "screen_universe": universe,
        "transitions": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect absent date-bounded receipts")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = checked_path(root / ARCHIVE)
        repo = Path(__file__).resolve().parents[1]
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(repo, archive, client)
        publish(checked_path(archive / DIAGNOSTIC / "coverage.json"), report)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
