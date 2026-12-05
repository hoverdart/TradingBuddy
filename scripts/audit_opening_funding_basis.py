"""Audit SOFR and EFFR effective-date coverage for a proposed XLF opening input."""

import argparse
import json
from bisect import bisect_left
from collections import Counter
from datetime import date, timedelta
from decimal import InvalidOperation
from itertools import pairwise
from pathlib import Path

from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import OBSERVATION_LOOKBACK, archived_response
from check_forward_coverage import DEFAULT_ROOT
from effr_source import NY_FED, current_rows
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-funding-basis-coverage-v1")
SOURCES = {
    "SOFR": "https://markets.newyorkfed.org/api/rates/secured/sofr/search.json",
    "EFFR": NY_FED,
}
# The November 25, 2024 publication was the first to apply the revised SOFR formula.
NEW_SOFR_METHOD_EFFECTIVE = date(2024, 11, 22)


def latest_earlier(dates, day):
    index = bisect_left(dates, day)
    return dates[index - 1] if index else None


def coverage(days, previous, histories):
    observed = {name: sorted(history) for name, history in histories.items()}
    matched_pairs = 0
    method_counts = Counter()
    missing_prior = []
    calendar_exceptions = []
    for day in days:
        prior = previous[day]
        latest = {name: latest_earlier(dates, day) for name, dates in observed.items()}
        if any(prior not in history for history in histories.values()):
            missing_prior.append(
                {
                    "opening_date_et": day.isoformat(),
                    "previous_equity_session_et": prior.isoformat(),
                    "rates_missing_on_previous_equity_session": [
                        name for name, history in histories.items() if prior not in history
                    ],
                }
            )
        sofr_date = latest["SOFR"]
        if sofr_date is not None and sofr_date == latest["EFFR"]:
            matched_pairs += 1
            if sofr_date >= NEW_SOFR_METHOD_EFFECTIVE:
                method_counts["updated"] += 1
            else:
                method_counts["original"] += 1
        if any(effective != prior for effective in latest.values()):
            calendar_exceptions.append(
                {
                    "opening_date_et": day.isoformat(),
                    "previous_equity_session_et": prior.isoformat(),
                    "latest_historical_effective_dates": {
                        name: effective.isoformat() if effective is not None else None
                        for name, effective in latest.items()
                    },
                }
            )
    return {
        "opening_sessions": len(days),
        "latest_historical_dates_match": matched_pairs,
        "matched_latest_dates_by_sofr_method": dict(method_counts),
        "both_rates_present_for_previous_equity_session": len(days) - len(missing_prior),
        "missing_previous_equity_session_rates": missing_prior,
        "effective_date_calendar_exceptions": calendar_exceptions,
    }


def audit(root, repo, *, fetch=False):
    calendar, approval_hash = approved_calendar(repo)
    config = read_config(checked_path(repo / "configs/experiment_v0.yaml"))
    first, last = calendar.index[[0, -1]].date
    start = first - OBSERVATION_LOOKBACK
    end = last - timedelta(days=1)
    params = {"startDate": str(start), "endDate": str(end), "type": "rate"}
    prior_grid = schedule(str(start), str(last)).index.date
    previous = {day: prior for prior, day in pairwise(prior_grid)}
    archive = checked_path(root / ARCHIVE)
    histories, sources = {}, {}
    for name, url in SOURCES.items():
        body, digest = archived_response(
            checked_path(archive / f"{name}.json"), url, params, fetch=fetch, source=name
        )
        rows = current_rows(body, start, end, rate_type=name)
        histories[name] = rows
        sources[name] = {
            "receipts_sha256": digest,
            "effective_date_rows": len(rows),
            "rows_with_revision_indicator": sum(bool(flag) for _, flag in rows.values()),
        }
    results = {}
    for split in SPLITS:
        bounds = config["date_splits"][split]
        days = calendar.loc[bounds["start"] : bounds["end"]].index.date
        results[split] = coverage(days, previous, histories)
    return {
        "scope": "historical_sofr_effr_effective_date_coverage_only",
        "experiment_config_sha256": approval_hash,
        "request": params,
        "sources": sources,
        "updated_sofr_first_effective_date": NEW_SOFR_METHOD_EFFECTIVE.isoformat(),
        "splits": results,
        "original_morning_receipt_times": "unverified",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--fetch", action="store_true", help="Collect absent New York Fed responses"
    )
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
