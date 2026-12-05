"""Audit dated SLOOS source coverage on the approved XLF opening calendar."""

import argparse
import json
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import requests
from alfred_vintage_source import vintage_observations, vintage_request
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import ALFRED, archived_response
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-sloos-v1")
BOARD = "https://www.federalreserve.gov/data/sloos/"
EDITION_MONTHS = ("202407", "202410", "202501", "202504", "202507", "202510", "202601", "202604")
SERIES = "DRTSCILM"
SERIES_START = date(1990, 4, 1)
DAY = timedelta(days=1)
ANSWERS = (
    "Tightened considerably",
    "Tightened somewhat",
    "Remained basically unchanged",
    "Eased somewhat",
    "Eased considerably",
    "Total",
)


def board_page(body, survey):
    page = BeautifulSoup(body, "html.parser")
    update = page.select_one("#lastUpdate")
    if update is None:
        raise ValueError(f"Missing SLOOS update date for {survey:%Y%m}")
    updated = datetime.strptime(update.get_text(" ", strip=True), "Last Update: %B %d, %Y").date()
    if not survey <= updated <= survey + timedelta(days=62):
        raise ValueError(f"SLOOS update date is out of range for {survey:%Y%m}")
    return page, updated


def table_cells(table):
    if table is None:
        raise ValueError("Expected the SLOOS standards table")
    return [
        [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
        for row in table.find_all("tr")
    ]


def response_counts(page):
    heading = page.select_one("#q1-1")
    rows = table_cells(page.select_one('table[aria-labelledby="q1 q1-1"]'))
    if (
        heading is None
        or not heading.get_text(" ", strip=True).startswith(
            "A. Standards for large and middle-market firms"
        )
        or rows[0][1] != "All Respondents"
        or rows[1][:2] != ["Banks", "Percent"]
        or tuple(row[0] for row in rows[2:]) != ANSWERS
    ):
        raise ValueError("Unexpected SLOOS question 1.A response table")
    categories = [int(row[1]) for row in rows[2:]]
    total = categories[-1]
    if any(count < 0 for count in categories) or total == 0 or sum(categories[:-1]) != total:
        raise ValueError("SLOOS response counts disagree with their total")
    return total, sum(categories[:2]), sum(categories[3:5])


def chart_value(page, survey):
    rows = table_cells(
        page.select_one('table[title="Figure 1: Measures of Supply and Demand for C&I Loans"]')
    )
    quarter = (survey.month - 1) // 3 + 1
    matching = [row for row in rows[2:] if row[0] == f"{survey.year}:{quarter}"]
    if (
        rows[0][1]
        != "Panel 1: Net Percentage of Domestic Respondents Tightening Standards for C&I Loans"
        or rows[1][:2] != ["Large and medium", "Small"]
        or len(matching) != 1
        or matching[0] != rows[-1]
    ):
        raise ValueError("Unexpected SLOOS chart panel or quarterly label")
    value = Decimal(matching[0][1])
    if not value.is_finite() or not -100 <= value <= 100:
        raise ValueError("Invalid SLOOS net percentage")
    return value


def read_edition(response, edition):
    survey = date(int(edition[:4]), int(edition[4:]), 1)
    pages, dates, receipts = {}, {}, {}
    for name in ("table-1", "chart-data"):
        body, receipts[name] = response(
            f"board-{edition}-{name}", f"{BOARD}sloos-{edition}-{name}.htm", {}
        )
        pages[name], dates[name] = board_page(body, survey)
    table_months = {heading.get_text(" ", strip=True) for heading in pages["table-1"].select("h5")}
    if f"(Status of Policy as of {survey:%B %Y})" not in table_months:
        raise ValueError(f"Wrong SLOOS response table edition for {edition}")
    total, tightened, eased = response_counts(pages["table-1"])
    chart = chart_value(pages["chart-data"], survey)
    reconstructed = (Decimal(100 * (tightened - eased)) / total).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    return {
        "survey_label_month": survey.isoformat(),
        "board_table_update_date_et": dates["table-1"].isoformat(),
        "board_chart_update_date_et": dates["chart-data"].isoformat(),
        "respondents": total,
        "tightened": tightened,
        "eased": eased,
        "board_chart_percent": str(chart),
        "response_count_percent_rounded": str(reconstructed),
        "board_receipts_sha256": receipts,
    }


def check_vintages(response, editions):
    dates = [date.fromisoformat(row["board_table_update_date_et"]) for row in editions]
    if dates != sorted(set(dates)):
        raise ValueError("SLOOS edition dates disagree with survey order")
    receipts = {}

    def check(edition):
        released, row = edition
        survey = date.fromisoformat(row["survey_label_month"])
        vintages = (released - DAY, released, released + DAY)
        params = vintage_request(SERIES, vintages, survey, survey)
        body, digest = response(f"alfred-survey-{survey}-with-following-date", ALFRED, params)
        # ALFRED can include earlier rows in the first column despite a requested start.
        histories = vintage_observations(body, SERIES, vintages, SERIES_START, survey)
        before, on_date, following = (histories[day].get(survey) for day in vintages)
        chart = Decimal(row["board_chart_percent"])
        sources_agree = (
            row["board_chart_update_date_et"] == released.isoformat()
            and before is None
            and chart == Decimal(row["response_count_percent_rounded"])
        )
        matches = sources_agree and on_date == chart
        matched_date = released if matches else None
        if sources_agree and on_date is None and following == chart:
            matched_date = released + DAY
        row.update(
            alfred_day_before=None if before is None else str(before),
            alfred_on_board_date=None if on_date is None else str(on_date),
            alfred_day_after=None if following is None else str(following),
            date_level_agreement=matches,
            crosschecked_date_et=matched_date.isoformat() if matched_date else None,
        )
        return released.isoformat(), digest

    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts.update(pool.map(check, zip(dates, editions, strict=True)))
    return dates, receipts


def opening_coverage(calendar, bounds, editions, dates):
    openings = {}
    for session in calendar.loc[bounds["start"] : bounds["end"]].itertuples():
        day = session.Index.date()
        index = bisect_left(dates, day) - 1
        edition = editions[index] if index >= 0 else None
        crosschecked = edition["crosschecked_date_et"] if edition else None
        openings[day.isoformat()] = {
            "opening_range_end_utc": (session.open + timedelta(minutes=30)).isoformat(),
            "full_session": session.close - session.open == timedelta(minutes=390),
            "same_day_edition_excluded": day in dates,
            "prior_dated_edition": edition["board_table_update_date_et"] if edition else None,
            "edition_crosschecked_date_et": crosschecked,
            "prior_dated_edition_verified": crosschecked is not None
            and crosschecked < day.isoformat(),
        }
    full = [row for row in openings.values() if row["full_session"]]
    return {
        "openings": openings,
        "summary": {
            "openings": len(openings),
            "openings_with_verified_prior_edition": sum(
                row["prior_dated_edition_verified"] for row in openings.values()
            ),
            "full_sessions": len(full),
            "verified_editions_at_full_sessions": sorted(
                {row["prior_dated_edition"] for row in full if row["prior_dated_edition_verified"]}
            ),
            "same_day_editions_excluded": sum(
                row["same_day_edition_excluded"] for row in openings.values()
            ),
        },
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    folder = checked_path(root / ARCHIVE)

    def response(name, url, params):
        return archived_response(
            checked_path(folder / f"{name}.json"), url, params, fetch=fetch, source="SLOOS"
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        editions = list(pool.map(lambda era: read_edition(response, era), EDITION_MONTHS))
    dates, receipts = check_vintages(response, editions)
    if not dates[0] < calendar.index[0].date() < dates[1] <= dates[-1] <= calendar.index[-1].date():
        raise ValueError("SLOOS source grid differs from the approved date scope")
    splits = {split: opening_coverage(calendar, bounds[split], editions, dates) for split in SPLITS}
    used = [
        set(result["summary"]["verified_editions_at_full_sessions"]) for result in splits.values()
    ]
    return {
        "scope": "sloos_dated_archive_coverage_only",
        "experiment_config_sha256": config_hash,
        "series": SERIES,
        "original_local_availability_at_openings": "unknown",
        "editions": editions,
        "alfred_receipts_sha256": receipts,
        "splits": splits,
        "verified_editions_shared_across_splits": sorted(set.intersection(*used)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        path = checked_path(root / ARCHIVE / "coverage-with-alfred-lag.json")
        publish(path, report)
    except (
        IndexError,
        InvalidOperation,
        KeyError,
        OSError,
        ValueError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "editions_matching_on_board_date": sum(
                    row["date_level_agreement"] for row in report["editions"]
                ),
                "editions_matching_by_following_date": sum(
                    row["crosschecked_date_et"] is not None for row in report["editions"]
                ),
                "editions": len(report["editions"]),
                "splits": {name: row["summary"] for name, row in report["splits"].items()},
                "shared_editions": report["verified_editions_shared_across_splits"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
