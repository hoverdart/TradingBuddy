"""Check morning standing repo source coverage on the approved XLF calendar."""

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import requests
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import archived_response
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from standing_repo_source import (
    API,
    ARCHIVE,
    MORNING_START,
    NOMINAL_START,
    morning_results,
    search_params,
)

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish


def opening_row(session, results):
    day = session.Index.date()
    cutoff = session.open + timedelta(minutes=30)
    context = {"opening_cutoff_utc": cutoff.isoformat()}
    if day < MORNING_START:
        return {**context, "source_status": "before_daily_morning_operations"}
    if day not in results:
        return {**context, "source_status": "morning_result_absent"}

    result = results[day]
    updated = datetime.fromisoformat(result["archive_last_updated_at_utc_assuming_eastern"])
    closed = datetime.fromisoformat(result["operation_close_at_utc"])
    return {
        **context,
        "source_status": "morning_result_present",
        "operation_id": result["operation_id"],
        "operation_method": result["operation_method"],
        "operation_open_et": result["operation_open_et"],
        "archive_last_updated_et_as_reported": result["archive_last_updated_et_as_reported"],
        "archive_last_updated_at_utc_assuming_eastern": updated.isoformat(),
        "archive_update_no_later_than_cutoff_under_eastern_assumption": updated <= cutoff,
        "archive_update_seconds_from_operation_close": int((updated - closed).total_seconds()),
        "published_zero_total_award": result["accepted_usd"] == 0,
        "published_zero_treasury_award": result["collateral"]["Treasury"]["accepted_usd"] == 0,
    }


def summarize(openings):
    present = {
        day: row
        for day, row in openings.items()
        if row["source_status"] == "morning_result_present"
    }
    lags = [row["archive_update_seconds_from_operation_close"] for row in present.values()]
    return {
        "opening_sessions": len(openings),
        "source_status_counts": dict(Counter(row["source_status"] for row in openings.values())),
        "morning_result_missing_dates": [
            day for day, row in openings.items() if row["source_status"] == "morning_result_absent"
        ],
        "operation_method_counts": dict(
            Counter(row["operation_method"] for row in present.values())
        ),
        "nonstandard_morning_start_dates": [
            day
            for day, row in present.items()
            if row["operation_open_et"] != NOMINAL_START.isoformat(timespec="minutes")
        ],
        "published_zero_total_awards": sum(
            row["published_zero_total_award"] for row in present.values()
        ),
        "published_zero_treasury_awards": sum(
            row["published_zero_treasury_award"] for row in present.values()
        ),
        "archive_updates_no_later_than_cutoff_under_eastern_assumption": sum(
            row["archive_update_no_later_than_cutoff_under_eastern_assumption"]
            for row in present.values()
        ),
        "archive_update_seconds_from_operation_close_range": [min(lags), max(lags)]
        if lags
        else None,
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    start, end = calendar.index[[0, -1]].date
    params = search_params(start, end)
    body, source = archived_response(
        checked_path(root / ARCHIVE / "results.json"),
        API,
        params,
        fetch=fetch,
        source="NY Fed repo",
    )
    results = morning_results(body, start, end)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    splits = {}
    for split in SPLITS:
        openings = {
            session.Index.date().isoformat(): opening_row(session, results)
            for session in calendar.loc[bounds[split]["start"] : bounds[split]["end"]].itertuples()
        }
        splits[split] = {"summary": summarize(openings), "openings": openings}
    return {
        "scope": "approved_xlf_morning_standing_repo_archive_coverage",
        "experiment_config_sha256": config_hash,
        "request": params,
        "source_response_receipt_sha256": source,
        "historical_archive_timestamp_zone_assumption": "America/New_York",
        "historical_first_publication_and_local_receipt_times": "unverified",
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (KeyError, OSError, TypeError, ValueError, requests.RequestException) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {split: result["summary"] for split, result in report["splits"].items()}, indent=2
        )
    )


if __name__ == "__main__":
    main()
