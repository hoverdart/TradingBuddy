"""Verify dated H.4.1 reserves and Treasury balance coverage on the XLF opening grid."""

import argparse
import json
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import InvalidOperation
from itertools import batched, pairwise
from pathlib import Path

import requests
from alfred_vintage_source import BATCH_SIZE, vintage_observations, vintage_request
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import ALFRED, archived_response
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

BOARD = "https://www.federalreserve.gov/releases/h41/"
ALFRED_METADATA = "https://alfred.stlouisfed.org/series"
ARCHIVE = Path("data/quarantine/opening-h41-liquidity-v1")
SERIES = {
    "WRESBAL": "Reserve balances with Federal Reserve Banks",
    "WTREGEN": "U.S. Treasury, General Account",
}
DAY = timedelta(days=1)
WEEK = timedelta(weeks=1)
UNITS_TO_MILLIONS = {
    "Billions of Dollars": 1000,
    "Billions of U.S. Dollars": 1000,
    "Millions of U.S. Dollars": 1,
}


def board_calendar(body, start, end):
    dates = []
    for year in json.loads(body):
        for month in year["Months"]:
            for stamp in month["Dates"]:
                released = datetime.strptime(stamp, "%Y%m%d").date()
                if (
                    f"{released:%Y%m}" != month["MonthValue"]
                    or str(released.year) != year["yearValue"]
                ):
                    raise ValueError(
                        f"H.4.1 release calendar disagrees with its month or year on {released}"
                    )
                if start <= released <= end:
                    dates.append(released)
    if not dates or len(set(dates)) != len(dates):
        raise ValueError("H.4.1 release dates are missing or duplicated")
    return tuple(sorted(dates))


def board_week(body, released):
    page = BeautifulSoup(body, "html.parser")
    label = page.select_one(".dates")
    text = " ".join(label.get_text(" ", strip=True).split()) if label is not None else ""
    if not text.startswith("Release Date: "):
        raise ValueError(f"Missing date in H.4.1 release document for {released}")
    dated = datetime.strptime(text.removeprefix("Release Date: "), "%B %d, %Y").date()
    if dated != released:
        raise ValueError(f"H.4.1 document disagrees with the requested release date {released}")

    selected = []
    for table in page.select("table"):
        head = table.thead
        if head is None or not head.get_text(" ", strip=True).startswith(
            "Reserve Bank credit, related items, and reserve balances of depository institutions"
        ):
            continue
        average = next(
            (
                cell
                for cell in head.select("td[id], th[id]")
                if cell.get_text(" ", strip=True).startswith("Week ended ")
            ),
            None,
        )
        if average is None or "Averages of daily figures" not in head.get_text(" ", strip=True):
            raise ValueError(f"Missing H.4.1 weekly-average column on {released}")
        rows = {}
        for row in table.select("tbody tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            if not cells or cells[0].get_text(" ", strip=True) not in SERIES.values():
                continue
            label = cells[0].get_text(" ", strip=True)
            values = [cell for cell in cells[1:] if average["id"] in cell.get("header", "").split()]
            if len(values) != 1 or label in rows:
                raise ValueError(f"Ambiguous H.4.1 weekly value on {released}: {label}")
            rows[label] = int(values[0].get_text(" ", strip=True).replace(",", ""))
        if rows:
            reference = datetime.strptime(
                average.get_text(" ", strip=True).removeprefix("Week ended "), "%b %d, %Y"
            ).date()
            selected.append((reference, rows))

    if len(selected) != 1:
        raise ValueError(f"H.4.1 balances must come from one Table 1 weekly column on {released}")
    ((reference, rows),) = selected
    if rows.keys() != set(SERIES.values()) or reference.weekday() != 2 or not reference < released:
        raise ValueError(f"Incomplete H.4.1 pair or invalid reference week on {released}")
    return reference, {series: rows[label] for series, label in SERIES.items()}


def vintage_units(body, series):
    page = BeautifulSoup(body, "html.parser")
    title = page.find("h1")
    if title is None or not title.get_text(" ", strip=True).endswith(f"({series})"):
        raise ValueError(f"Unexpected ALFRED series metadata for {series}")
    # The on-page display also has a units label. The vintage history is a table.
    table = next(
        (
            tag.find_parent("table")
            for tag in page.find_all("td")
            if tag.get_text(" ", strip=True) == "Units"
        ),
        None,
    )
    if table is None:
        raise ValueError(f"Missing ALFRED vintage units for {series}")
    periods = []
    in_units = False
    for row in table.select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td", recursive=False)]
        if not cells or not cells[0]:
            continue
        if cells[0] == "Units":
            in_units = True
        elif in_units:
            if cells[0] == "Frequency":
                break
            name, starts, ends = cells
            periods.append((date.fromisoformat(starts), date.fromisoformat(ends), name))
    if (
        not periods
        or any(end < start or name not in UNITS_TO_MILLIONS for start, end, name in periods)
        or any(left[1] + DAY != right[0] for left, right in pairwise(periods))
    ):
        raise ValueError(f"Unrecognized or discontinuous ALFRED unit history for {series}")
    return periods


def vintage_pairs(root, wanted, fetch):
    jobs = [(series, chunk) for series in SERIES for chunk in batched(wanted, BATCH_SIZE)]

    def batch(job):
        series, chunk = job
        start, end = chunk[0] - 3 * WEEK, chunk[-1]
        name = f"{series}-{chunk[0]}-to-{end}"
        body, digest = archived_response(
            checked_path(root / f"{name}.json"),
            ALFRED,
            vintage_request(series, chunk, start, end),
            fetch=fetch,
            source=f"ALFRED {series}",
        )
        return series, name, digest, vintage_observations(body, series, chunk, start, end)

    histories = {series: {} for series in SERIES}
    digests = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for series, name, digest, rows in pool.map(batch, jobs):
            histories[series].update(rows)
            digests[name] = digest
    return histories, digests


def dated_agreement(histories, units, vintage, reference, levels):
    legs = {}
    for series, expected in levels.items():
        if vintage not in histories[series]:
            return None
        matching_units = [name for start, end, name in units[series] if start <= vintage <= end]
        if len(matching_units) != 1:
            raise ValueError(f"No unique unit for {series} vintage {vintage}")
        observed = histories[series][vintage].get(reference)
        normalized = (
            observed * UNITS_TO_MILLIONS[matching_units[0]] if observed is not None else None
        )
        legs[series] = (
            "missing" if normalized is None else "matches" if normalized == expected else "differs"
        )
    return legs


def first_matching_vintage(by_day):
    return next(
        (
            vintage.isoformat()
            for vintage, legs in by_day.items()
            if legs and set(legs.values()) == {"matches"}
        ),
        None,
    )


def opening_row(opening, releases, weekly):
    day = opening.Index.date()
    # Board's release calendar supplies a date, so same-day pages are excluded at the open.
    position = bisect_left(releases, day)
    if position == 0:
        raise ValueError(f"No H.4.1 release precedes the {day} opening")
    released = releases[position - 1]
    week = weekly[released]
    verified_vintage = week["first_matching_alfred_vintage"]
    return {
        "opening_cutoff_utc": (opening.open + timedelta(minutes=30)).isoformat(),
        "regular_session": opening.close - opening.open == timedelta(minutes=390),
        "board_release_date_et": released.isoformat(),
        "reference_wednesday": week["reference_wednesday"],
        "reference_age_calendar_days": (day - date.fromisoformat(week["reference_wednesday"])).days,
        "same_day_board_release_excluded": day in weekly,
        "both_alfred_legs_match_by_prior_date": (
            verified_vintage is not None and date.fromisoformat(verified_vintage) < day
        ),
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = calendar.index[[0, -1]].date
    root = checked_path(root / ARCHIVE)
    index, index_hash = archived_response(
        checked_path(root / "board-release-index.json"),
        BOARD + "releaseDates.json",
        {},
        fetch=fetch,
        source="Board H.4.1 release calendar",
    )
    releases = board_calendar(index, first - 3 * WEEK, last)
    if releases[0] >= first:
        raise ValueError("Missing H.4.1 release before the first approved opening")

    def release(day):
        body, digest = archived_response(
            checked_path(root / f"board-{day}.json"),
            f"{BOARD}{day:%Y%m%d}/",
            {},
            fetch=fetch,
            source="Board H.4.1",
        )
        return board_week(body, day), digest

    with ThreadPoolExecutor(max_workers=4) as pool:
        documents = dict(zip(releases, pool.map(release, releases), strict=True))
    references = [item[0][0] for item in documents.values()]
    if any(right - left != WEEK for left, right in pairwise(references)):
        raise ValueError("Archived H.4.1 reference weeks are not consecutive")

    metadata, units = {}, {}
    for series in SERIES:
        body, digest = archived_response(
            checked_path(root / f"{series}-metadata.json"),
            ALFRED_METADATA,
            {"seid": series},
            fetch=fetch,
            source=f"ALFRED {series} units",
        )
        units[series] = vintage_units(body, series)
        metadata[series] = {
            "receipt_sha256": digest,
            "unit_periods": [
                [start.isoformat(), end.isoformat(), name] for start, end, name in units[series]
            ],
        }
    wanted = sorted(set(releases) | {day + DAY for day in releases if day + DAY <= last})
    vintages, vintage_hashes = vintage_pairs(root, wanted, fetch)
    weekly = {}
    for day, ((reference, levels), digest) in documents.items():
        by_day = {
            vintage: dated_agreement(vintages, units, vintage, reference, levels)
            for vintage in (day, day + DAY)
        }
        matching = first_matching_vintage(by_day)
        later_checks = {}
        if matching is None:
            followup = [day + delta * DAY for delta in range(8) if day + delta * DAY <= last]
            expanded, hashes = vintage_pairs(root, followup, fetch)
            vintage_hashes.update(hashes)
            comparisons = {
                day: dated_agreement(expanded, units, day, reference, levels) for day in followup
            }
            if any(comparisons.get(day) != agreement for day, agreement in by_day.items()):
                raise ValueError(f"ALFRED follow-up disagrees with the original vintages for {day}")
            later_checks = {
                date.isoformat(): legs for date, legs in comparisons.items() if date not in by_day
            }
            matching = first_matching_vintage(comparisons)
        weekly[day] = {
            "reference_wednesday": reference.isoformat(),
            "board_receipt_sha256": digest,
            "alfred_release_day_agreement": by_day[day],
            "alfred_next_calendar_day_agreement": by_day[day + DAY],
            "alfred_followup_agreement": later_checks,
            "first_matching_alfred_vintage": matching,
        }

    splits, regular_references = {}, {}
    for split in SPLITS:
        openings = {
            session.Index.date().isoformat(): opening_row(session, releases, weekly)
            for session in calendar.loc[bounds[split]["start"] : bounds[split]["end"]].itertuples()
        }
        regular = [row for row in openings.values() if row["regular_session"]]
        regular_references[split] = {row["reference_wednesday"] for row in regular}
        splits[split] = {
            "summary": {
                "approved_openings": len(openings),
                "regular_openings": len(regular),
                "regular_openings_with_both_alfred_legs_by_prior_day": sum(
                    row["both_alfred_legs_match_by_prior_date"] for row in regular
                ),
                "distinct_regular_reference_weeks": len(regular_references[split]),
                "regular_reference_age_days": [
                    min(row["reference_age_calendar_days"] for row in regular),
                    max(row["reference_age_calendar_days"] for row in regular),
                ],
                "same_day_releases_excluded": sum(
                    row["same_day_board_release_excluded"] for row in openings.values()
                ),
            },
            "openings": openings,
        }
    return {
        "scope": "xlf_opening_h41_publisher_and_dated_archive_coverage_only",
        "experiment_config_sha256": config_hash,
        "board_release_index_receipt_sha256": index_hash,
        "alfred_metadata": metadata,
        "alfred_receipt_sha256": vintage_hashes,
        "weekly_evidence": {day.isoformat(): evidence for day, evidence in weekly.items()},
        "reference_weeks_shared_between_regular_splits": sorted(
            set.intersection(*regular_references.values())
        ),
        "original_local_receipts_by_opening": "unverified",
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
        publish(checked_path(root / ARCHIVE / "reconciliation.json"), report)
    except (
        InvalidOperation,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))
    print(
        json.dumps({split: data["summary"] for split, data in report["splits"].items()}, indent=2)
    )


if __name__ == "__main__":
    main()
