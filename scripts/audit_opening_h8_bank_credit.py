"""Audit dated Fed H.8 loan and deposit coverage on approved XLF opening dates."""

import argparse
import json
from bisect import bisect_left
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path

import requests
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_opening_h41_liquidity import board_calendar
from audit_spy_cash_rate_coverage import archived_response
from bs4 import BeautifulSoup, SoupStrainer
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

BOARD = "https://www.federalreserve.gov/releases/h8/"
ARCHIVE = Path("data/quarantine/opening-h8-bank-credit-v1")
WEEK = timedelta(weeks=1)
LEGS = {
    "commercial_and_industrial_loans": (10, "Commercial and industrial loans"),
    "deposits": (34, "Deposits"),
}


def board_weeks(body, released):
    page = BeautifulSoup(
        body, "html.parser", parse_only=SoupStrainer(class_=["dates", "data-table"])
    )
    dateline = page.select_one(".dates")
    if dateline is None:
        raise ValueError(f"Missing Board H.8 release date on {released}")
    release_text = dateline.get_text(" ", strip=True)
    if datetime.strptime(release_text, "Release Date: %B %d, %Y").date() != released:
        raise ValueError(f"Board H.8 release date disagrees on {released}")
    table = page.select_one("#h8t2")
    if table is None or table.get("title") != (
        "Table 2. Assets and Liabilities of Commercial Banks in the United States"
    ):
        raise ValueError(f"Missing Board H.8 Table 2 on {released}")
    units = table.parent.select_one(".tableunit")
    if (
        units is None
        or units.get_text(" ", strip=True) != "Seasonally adjusted, billions of dollars."
    ):
        raise ValueError(f"Unexpected Board H.8 Table 2 units on {released}")

    columns = {}
    for heading in table.select('thead th[headers="h8t2a10"]'):
        label = heading.get_text(" ", strip=True)
        week = datetime.strptime(f"{label} {released.year}", "%b %d %Y").date()
        if week > released:
            week = datetime.strptime(f"{label} {released.year - 1}", "%b %d %Y").date()
        columns[heading["id"]] = week
    weeks = tuple(columns.values())
    if (
        len(weeks) != 4
        or any(week.weekday() != 2 or week >= released for week in weeks)
        or any(right - left != WEEK for left, right in pairwise(weeks))
    ):
        raise ValueError(f"Invalid Board H.8 Wednesday columns on {released}")

    values = {week: {} for week in weeks}
    for leg, (number, label) in LEGS.items():
        row = table.select_one(f"#h8t2r{number}b")
        if row is None or row.get_text(" ", strip=True) != label:
            raise ValueError(f"Unexpected Board H.8 {leg} row on {released}")
        for column, week in columns.items():
            (cell,) = row.parent.select(f'td[headers~="{column}"]')
            level = Decimal(cell.get_text(strip=True).replace(",", ""))
            if not level.is_finite() or level <= 0:
                raise ValueError(f"Invalid Board H.8 {leg} level for {week} on {released}")
            values[week][leg] = level
    return values


def release_evidence(documents):
    first_values = {}
    evidence = {}
    for released, (weeks, digest) in documents.items():
        latest = max(weeks)
        previous = latest - WEEK
        first = first_values.get(previous)
        evidence[released] = {
            "reference_wednesday": latest.isoformat(),
            "previous_wednesday": previous.isoformat(),
            "reference_to_release_days": (released - latest).days,
            "previous_week_first_release_et": first[0].isoformat() if first else None,
            "revised_legs_since_previous_week_first_release": (
                [leg for leg in LEGS if weeks[previous][leg] != first[1][leg]] if first else None
            ),
            "receipt_sha256": digest,
        }
        first_values.setdefault(latest, (released, weeks[latest]))
    return evidence


def opening_coverage(calendar, bounds, releases, evidence):
    openings = {}
    for session in calendar.loc[bounds["start"] : bounds["end"]].itertuples():
        day = session.Index.date()
        index = bisect_left(releases, day)
        if not index:
            raise ValueError(f"No H.8 release precedes the {day} opening")
        released = releases[index - 1]
        date_age = (
            day - datetime.fromisoformat(evidence[released]["reference_wednesday"]).date()
        ).days
        openings[day.isoformat()] = {
            "opening_cutoff_utc": (session.open + timedelta(minutes=30)).isoformat(),
            "full_session": session.close - session.open == timedelta(minutes=390),
            "board_release_date_et": released.isoformat(),
            "reference_wednesday": evidence[released]["reference_wednesday"],
            "reference_age_days": date_age,
            "same_day_release_excluded": day in evidence,
        }
    regular = [row for row in openings.values() if row["full_session"]]
    dates = {row["board_release_date_et"] for row in regular}
    ages = [row["reference_age_days"] for row in regular]
    return {
        "openings": openings,
        "summary": {
            "openings_with_prior_release": len(openings),
            "full_sessions_with_prior_release": len(regular),
            "distinct_releases_at_full_sessions": len(dates),
            "reference_age_days_at_full_sessions": [min(ages), max(ages)],
            "same_day_releases_excluded_at_full_sessions": sum(
                row["same_day_release_excluded"] for row in regular
            ),
        },
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = calendar.index[[0, -1]].date
    root = checked_path(root / ARCHIVE)

    def response(name, url):
        return archived_response(
            checked_path(root / f"{name}.json"), url, {}, fetch=fetch, source="Board H.8"
        )

    index, index_hash = response("board-release-index", BOARD + "releaseDates.json")
    releases = board_calendar(index, first - 3 * WEEK, last, source="H.8")

    def release(day):
        body, digest = response(f"board-{day}", f"{BOARD}{day:%Y%m%d}/")
        return board_weeks(body, day), digest

    with ThreadPoolExecutor(max_workers=4) as pool:
        documents = dict(zip(releases, pool.map(release, releases), strict=True))
    evidence = release_evidence(documents)
    return {
        "scope": "xlf_opening_h8_dated_archive_coverage_and_revisions",
        "experiment_config_sha256": config_hash,
        "board_release_index_receipt_sha256": index_hash,
        "original_local_availability_at_openings": "unverified",
        "releases": {day.isoformat(): row for day, row in evidence.items()},
        "splits": {
            split: opening_coverage(calendar, bounds[split], releases, evidence) for split in SPLITS
        },
    }


def summarize(report):
    releases = report["releases"]
    revisions = [row["revised_legs_since_previous_week_first_release"] for row in releases.values()]
    split_weeks = {}
    for name, data in report["splits"].items():
        editions = {
            row["board_release_date_et"] for row in data["openings"].values() if row["full_session"]
        }
        split_weeks[name] = {
            releases[day][field]
            for day in editions
            for field in ("reference_wednesday", "previous_wednesday")
        }
    return {
        "board_releases": len(releases),
        "release_lag_days": dict(
            Counter(row["reference_to_release_days"] for row in releases.values())
        ),
        "previous_weeks_with_an_earlier_first_print": sum(legs is not None for legs in revisions),
        "previous_weeks_with_revisions": sum(bool(legs) for legs in revisions),
        "revised_previous_weeks_by_leg": {
            leg: sum(leg in legs for legs in revisions if legs is not None) for leg in LEGS
        },
        "reference_or_baseline_weeks_shared_across_splits": sorted(
            set.intersection(*split_weeks.values())
        ),
        "opening_coverage_by_split": {
            name: data["summary"] for name, data in report["splits"].items()
        },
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
    except (InvalidOperation, KeyError, ValueError, OSError, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps(summarize(report), indent=2))


if __name__ == "__main__":
    main()
