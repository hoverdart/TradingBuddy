"""Check Chicago Fed NFCI risk subindex release-date coverage and revisions for XLF."""

import argparse
import json
from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import date, time, timedelta
from decimal import InvalidOperation
from itertools import batched
from pathlib import Path
from zoneinfo import ZoneInfo

from alfred_vintage_source import BATCH_SIZE, vintage_observations, vintage_request
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import ALFRED, archived_response
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-nfci-risk-vintages-v1")
RELEASE_DATES = "https://alfred.stlouisfed.org/release/downloaddates"
RELEASE_PARAMS = {"ff": "txt", "rid": "221"}
SERIES = "NFCIRISK"
EASTERN = ZoneInfo("America/New_York")
LEAD_IN = timedelta(weeks=6)


def release_dates(body):
    lines = body.decode("utf-8-sig").splitlines()
    if "Release: Chicago Fed National Financial Conditions Index" not in lines:
        raise ValueError("Unexpected ALFRED NFCI release calendar")
    marker = lines.index("Release Dates:")
    table = [line.strip() for line in lines[marker + 1 :] if line.strip()]
    if len(table) < 3 or table[0] != "----------" or table[-1] != "----------":
        raise ValueError("ALFRED NFCI release-date table is incomplete")
    dates = tuple(date.fromisoformat(line) for line in table[1:-1])
    if not dates or tuple(sorted(set(dates))) != dates:
        raise ValueError("ALFRED NFCI release dates are empty, duplicated or unordered")
    return dates


def release_evidence(releases, versions, final):
    events, before_latest = {}, None
    no_new_observation = []
    for release in releases:
        values = versions[release]
        if not values or any(day.weekday() != 4 or day >= release for day in values):
            raise ValueError(
                f"Expected vintage {release} to contain only earlier Friday observations"
            )
        latest = max(values)
        if before_latest is not None and latest < before_latest:
            raise ValueError(f"Newest NFCI risk observation regressed on {release}")
        added = (
            [latest]
            if before_latest is None
            else sorted(day for day in values if day > before_latest)
        )
        if not added:
            no_new_observation.append(release.isoformat())
        for day in added:
            if day not in final:
                raise ValueError(
                    f"End-of-window vintage lacks the previously observed Friday {day}"
                )
            events[day] = {
                "reference_friday": day.isoformat(),
                "first_observed_vintage": release.isoformat(),
                "vintage_lag_calendar_days": (release - day).days,
                "revised_in_end_of_window_vintage": final[day] != values[day],
            }
        before_latest = latest
    return events, no_new_observation


def opening_check(session, reference_by_vintage, ordered):
    day = session.Index.date()
    earlier = bisect_left(ordered, day)
    through_day = bisect_right(ordered, day)
    before = reference_by_vintage[ordered[earlier - 1]] if earlier else None
    same = reference_by_vintage[ordered[through_day - 1]] if through_day else None
    return {
        "opening_cutoff_utc": (session.open + timedelta(minutes=30)).isoformat(),
        "regular_session": session.close.tz_convert(EASTERN).time() == time(16),
        "latest_new_reference_before_opening_date": before,
        "latest_new_reference_including_opening_date": same,
        "opening_date_vintage_adds_reference": before != same,
        "prior_reference_age_calendar_days": (day - date.fromisoformat(before)).days
        if before
        else None,
    }


def summarize(openings):
    before = [row for row in openings.values() if row["latest_new_reference_before_opening_date"]]
    weeks = {row["latest_new_reference_before_opening_date"] for row in before}
    return {
        "opening_sessions": len(openings),
        "openings_with_strictly_earlier_vintage": len(before),
        "regular_openings_with_strictly_earlier_vintage": sum(
            row["regular_session"] for row in before
        ),
        "distinct_fridays_used_by_strictly_earlier_vintages": len(weeks),
        "opening_dates_with_a_new_reference_in_same_date_vintage": [
            day for day, row in openings.items() if row["opening_date_vintage_adds_reference"]
        ],
        "prior_reference_age_calendar_days": dict(
            sorted(Counter(row["prior_reference_age_calendar_days"] for row in before).items())
        ),
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    config = read_config(checked_path(repo / "configs/experiment_v0.yaml"))
    if config["early_close_policy"] != "skip" or config["entry_window"].split("-")[0] != "10:00":
        raise ValueError("Expected the approved 10:00 Eastern opener and early-close policy")
    first, last = calendar.index[[0, -1]].date
    start = first - LEAD_IN
    directory = checked_path(root / ARCHIVE)
    date_body, date_hash = archived_response(
        checked_path(directory / "release-dates.json"),
        RELEASE_DATES,
        RELEASE_PARAMS,
        fetch=fetch,
        source="ALFRED NFCI release dates",
    )
    releases = tuple(
        day for day in release_dates(date_body) if start + timedelta(weeks=2) <= day <= last
    )
    if not releases or releases[0] >= first:
        raise ValueError("No NFCI risk release lead-in for the approved dates")
    wanted = tuple(sorted(set(releases) | {last}))
    batches = tuple(batched(wanted, BATCH_SIZE))
    tail_start = max(start, batches[-1][0] - timedelta(weeks=3))
    versions, source_hashes = {}, {}
    for chunk in batches:
        name = f"alfred-{chunk[0]}-to-{chunk[-1]}"
        # Fetch the full comparison vintage separately from the last release batch.
        lower = start
        if last in chunk:
            lower = tail_start
            name += "-recent"
        body, source_hashes[name] = archived_response(
            checked_path(directory / f"{name}.json"),
            ALFRED,
            vintage_request(SERIES, chunk, lower, last),
            fetch=fetch,
            source=f"ALFRED {SERIES}",
        )
        versions.update(vintage_observations(body, SERIES, chunk, lower, last))

    comparison = f"alfred-end-vintage-{last}"
    body, source_hashes[comparison] = archived_response(
        checked_path(directory / f"{comparison}.json"),
        ALFRED,
        vintage_request(SERIES, (last,), start, last),
        fetch=fetch,
        source=f"ALFRED {SERIES} end-of-window vintage",
    )
    final = vintage_observations(body, SERIES, (last,), start, last)[last]
    if versions[last] != {day: value for day, value in final.items() if day >= tail_start}:
        raise ValueError("End-of-window NFCI vintage differs between its batch and single request")
    events, repeated = release_evidence(releases, versions, final)
    reference_by_vintage = {
        date.fromisoformat(event["first_observed_vintage"]): week.isoformat()
        for week, event in sorted(events.items())
    }
    ordered = sorted(reference_by_vintage)
    splits = {}
    for name in SPLITS:
        bounds = config["date_splits"][name]
        openings = {
            session.Index.date().isoformat(): opening_check(session, reference_by_vintage, ordered)
            for session in calendar.loc[bounds["start"] : bounds["end"]].itertuples()
        }
        splits[name] = {"summary": summarize(openings), "openings": openings}
    end_window = [
        event
        for event in events.values()
        if first <= date.fromisoformat(event["first_observed_vintage"]) <= last
    ]
    return {
        "scope": "historical_nfci_risk_vintage_coverage_only",
        "series": SERIES,
        "experiment_config_sha256": config_hash,
        "vintage_resolution": "calendar_date_only",
        "original_local_receipts": "unverified",
        "alfred_release_dates_sha256": date_hash,
        "alfred_vintage_receipts": source_hashes,
        "end_of_window_vintage": last.isoformat(),
        "reference_weeks_first_observed_in_approved_window": len(end_window),
        "reference_weeks_revised_at_end_of_window": sum(
            row["revised_in_end_of_window_vintage"] for row in end_window
        ),
        "first_observation_lags_calendar_days": dict(
            sorted(Counter(row["vintage_lag_calendar_days"] for row in end_window).items())
        ),
        "release_dates_without_new_friday_value": repeated,
        "weekly_evidence": {day.isoformat(): row for day, row in events.items()},
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect absent ALFRED receipts")
    args = parser.parse_args()
    try:
        repo = Path(__file__).resolve().parents[1]
        root = _check(args.root, collection=True)
        report = audit(root, repo, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    payload = {
        key: value
        for key, value in report.items()
        if key not in ("weekly_evidence", "splits", "alfred_vintage_receipts")
    }
    payload["splits"] = {name: group["summary"] for name, group in report["splits"].items()}
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
