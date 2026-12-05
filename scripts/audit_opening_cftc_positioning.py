"""Audit CFTC equity futures positioning clocks on the approved XLF calendar."""

import argparse
import json
from datetime import UTC, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import archived_response
from bs4 import BeautifulSoup
from cftc_equity_positioning_source import API, ARCHIVE, CONTRACT, report_query, report_rows
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import stamp

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ANNOUNCEMENT = "https://www.cftc.gov/PressRoom/PressReleases/9147-25"
EASTERN = ZoneInfo("America/New_York")
WEEK = timedelta(days=7)
RELEASE_TIME = time(15, 30)


def week_start(day):
    return day - timedelta(days=day.weekday())


def regular_release(day):
    friday = week_start(day) + timedelta(days=4)
    return datetime.combine(friday, RELEASE_TIME, EASTERN).astimezone(UTC)


def announced_catchup_dates(body):
    soup = BeautifulSoup(body, "html.parser")
    for table in soup.find_all("table"):
        cells = [
            [cell.get_text(strip=True) for cell in row.find_all(["th", "td"])]
            for row in table.find_all("tr")
        ]
        if cells and cells[0] == ["COT Report Date", "Original Publish Date", "New Publish Date"]:
            break
    else:
        raise ValueError("Cannot identify the December 2025 CFTC catch-up announcement")
    planned = {}
    for report_date, original, revised in cells[1:]:
        day, initial, new = (
            datetime.strptime(value.rstrip("+"), "%m/%d/%Y").date()
            for value in (report_date, original, revised)
        )
        if day in planned or not day < initial <= new:
            raise ValueError(f"Unexpected CFTC catch-up calendar row for {day}")
        planned[day] = {
            "original_release_date_et": str(initial),
            "revised_release_date_et": str(new),
        }
    if len(planned) != 13:
        raise ValueError("CFTC catch-up announcement is incomplete")
    return planned


def latest_visible(clocks, cutoff):
    return max((day for day, available in clocks.items() if available <= cutoff), default=None)


def opening_coverage(session, platform, nominal):
    day = session.Index.date()
    cutoff = session.open + timedelta(minutes=30)
    observed = latest_visible(platform, cutoff)
    scheduled = latest_visible(nominal, cutoff)
    if observed is None or scheduled is None:
        raise ValueError(f"No CFTC lead-in on the approved opening {day}")
    return {
        "opening_cutoff_utc": cutoff.isoformat(),
        "latest_report_date_by_platform_metadata": observed.isoformat(),
        "latest_report_date_by_regular_friday_schedule": scheduled.isoformat(),
        "platform_selected_report_age_days": (day - observed).days,
        "nominal_schedule_selects_a_newer_report": scheduled > observed,
    }


def historical_rows(folder, start, end, *, fetch):
    path = checked_path(folder / "platform.json")
    body, digest = archived_response(
        path, API, report_query(start, end), fetch=fetch, source="CFTC TFF"
    )
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("CFTC source receipt changed while reading its timestamp")
    rows = report_rows(body, start, end, stamp(json.loads(raw)["retrieved_at_utc"]))
    expected = {start + number * WEEK for number in range((end - start) // WEEK + 1)}
    if {week_start(day) for day in rows} != expected or len(rows) != len(expected):
        raise ValueError("Missing or duplicate CFTC report weeks within the approved audit scope")
    return rows, digest


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    first, end = calendar.index[[0, -1]].date
    start = week_start(first) - 4 * WEEK
    folder = checked_path(root / ARCHIVE)
    rows, archive_hash = historical_rows(folder, start, end, fetch=fetch)
    notice, notice_hash = archived_response(
        checked_path(folder / "catchup-announcement.json"),
        ANNOUNCEMENT,
        {},
        fetch=fetch,
        source="CFTC backlog announcement",
    )
    planned = announced_catchup_dates(notice)
    platform = {day: stamp(row["api_row_updated_at_utc"]) for day, row in rows.items()}
    nominal = {day: regular_release(day) for day in rows}
    catchup = {}
    for day, plan in planned.items():
        created = stamp(rows[day]["api_row_created_at_utc"]).astimezone(EASTERN)
        catchup[str(day)] = {
            **plan,
            "api_row_created_at_utc": rows[day]["api_row_created_at_utc"],
            "api_creation_matches_revised_release_date": str(created.date())
            == plan["revised_release_date_et"],
        }
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    splits = {}
    for split in SPLITS:
        openings = {
            session.Index.date().isoformat(): opening_coverage(session, platform, nominal)
            for session in calendar.loc[bounds[split]["start"] : bounds[split]["end"]].itertuples()
        }
        ages = [row["platform_selected_report_age_days"] for row in openings.values()]
        splits[split] = {
            "openings": openings,
            "summary": {
                "approved_openings": len(openings),
                "distinct_report_dates_by_platform_metadata": len(
                    {row["latest_report_date_by_platform_metadata"] for row in openings.values()}
                ),
                "regular_friday_schedule_selects_newer_report_count": sum(
                    row["nominal_schedule_selects_a_newer_report"] for row in openings.values()
                ),
                "platform_selected_report_age_calendar_days_range": [min(ages), max(ages)],
            },
        }
    return {
        "scope": "xlf_cftc_futures_only_platform_timestamp_coverage",
        "contract": CONTRACT,
        "historical_exact_publication_and_local_receipt_times": "unverified",
        "experiment_config_sha256": config_hash,
        "platform_receipt_sha256": archive_hash,
        "backlog_announcement_receipt_sha256": notice_hash,
        "archived_reports": {
            str(day): {key: value for key, value in row.items() if key != "values"}
            for day, row in rows.items()
        },
        "catchup_calendar_check": catchup,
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
    except (OSError, KeyError, TypeError, ValueError, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps({split: report["splits"][split]["summary"] for split in SPLITS}, indent=2))


if __name__ == "__main__":
    main()
