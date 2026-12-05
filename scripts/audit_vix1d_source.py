"""Check launch boundaries and daily coverage for a future intraday VIX1D input."""

import argparse
import csv
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
from pathlib import Path

from audit_spy_cash_rate_coverage import archived_response
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/vix1d-source-coverage-v1")
HISTORY = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX1D_History.csv"
FIRST = date(2022, 5, 13)
LAUNCH = date(2023, 4, 24)
FIELDS = ("OPEN", "HIGH", "LOW", "CLOSE")
DAY = timedelta(days=1)


def daily_levels(body, start, end):
    reader = csv.DictReader(StringIO(body.decode("utf-8-sig")))
    if reader.fieldnames != ["DATE", *FIELDS]:
        raise ValueError("Unexpected Cboe VIX1D history columns")
    days = {}
    previous = None
    for row in reader:
        day = datetime.strptime(row["DATE"], "%m/%d/%Y").date()
        if not start <= day <= end:
            continue
        if previous is not None and day <= previous:
            raise ValueError("VIX1D has a duplicate or unordered observation date")
        previous = day
        opened, high, low, close = values = tuple(Decimal(row[field]) for field in FIELDS)
        if (
            None in row
            or not all(value.is_finite() and value > 0 for value in values)
            or not low <= min(opened, close) <= max(opened, close) <= high
        ):
            raise ValueError(f"Invalid VIX1D daily levels for {day}")
        days[day] = values
    return days


def period_coverage(levels, start, end):
    expected = {stamp.date() for stamp in schedule(start.isoformat(), end.isoformat()).index}
    observed = {day for day in levels if start <= day <= end}
    return {
        "start_date_et": start.isoformat(),
        "end_date_et": end.isoformat(),
        "expected_exchange_sessions": len(expected),
        "sessions_with_daily_rows": len(observed & expected),
        "missing_exchange_sessions_et": [day.isoformat() for day in sorted(expected - observed)],
        "non_exchange_session_rows_et": [day.isoformat() for day in sorted(observed - expected)],
        "exchange_sessions_with_equal_ohlc": sum(
            len(set(levels[day])) == 1 for day in observed & expected
        ),
    }


def audit(root, repo, *, fetch=False):
    config_dir = checked_path(repo / "configs")
    experiment = checked_path(config_dir / "experiment_v0.yaml")
    approval = read_config(checked_path(config_dir / "replay_approval_v1.yaml"))
    config_hash = sha256(experiment.read_bytes()).hexdigest()
    if config_hash != approval["experiment_sha256"]:
        raise ValueError("Experiment date grid differs from the frozen approval")
    date_splits = read_config(experiment)["date_splits"]
    bounds = {
        name: tuple(date.fromisoformat(date_splits[name][key]) for key in ("start", "end"))
        for name in ("exploration", "validation")
    }
    start, end = bounds["exploration"][0], bounds["validation"][1]
    if not FIRST < LAUNCH < start <= end:
        raise ValueError("Unexpected prelaunch or approved VIX1D coverage dates")
    archive = checked_path(_check(root, collection=True) / ARCHIVE)
    body, digest = archived_response(
        checked_path(archive / "cboe-vix1d-daily.json"), HISTORY, {}, fetch=fetch, source="VIX1D"
    )
    levels = daily_levels(body, FIRST, end)
    return {
        "scope": "vix1d_input_coverage_only",
        "public_launch_date_et": LAUNCH.isoformat(),
        "prelaunch_reconstructed_daily_history": period_coverage(levels, FIRST, LAUNCH - DAY),
        "postlaunch_before_approved_exploration": period_coverage(levels, LAUNCH, start - DAY),
        "approved_session_calendars": {
            name: period_coverage(levels, *dates) for name, dates in bounds.items()
        },
        "same_session_opening_cutoff_evidence": "unobserved_from_daily_export",
        "original_intraday_receipts": "unobserved",
        "experiment_config_sha256": config_hash,
        "daily_history_receipt_sha256": digest,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        repo = Path(__file__).resolve().parents[1]
        report = audit(root, repo, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
