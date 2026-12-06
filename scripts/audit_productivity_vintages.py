"""Match the 2026 BLS productivity release dates to their original DOL editions."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin

from audit_eia_crude_inventory import EASTERN, HEADING_DATE, long_date, read_source
from bs4 import BeautifulSoup
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from tradingbuddy.data.access import _check

INDEX = "https://www.dol.gov/newsroom/economicdata"
BLS_CALENDAR = "https://www.bls.gov/productivity/schedule-releases.htm"
EDITIONS = {
    "2025Q3": (date(2026, 1, 8), date(2026, 1, 29)),
    "2025Q4": (date(2026, 3, 5), date(2026, 3, 24)),
    "2026Q1": (date(2026, 5, 7), date(2026, 6, 4)),
    "2026Q2": (date(2026, 8, 6), date(2026, 9, 3)),
    "2026Q3": (date(2026, 11, 5), date(2026, 12, 8)),
}
ORDINALS = ("first", "second", "third", "fourth")
FIELDS = (
    "productivity",
    "output",
    "hours_worked",
    "hourly_compensation",
    "real_hourly_compensation",
    "unit_labor_costs",
)
CLOCK = re.compile(rf"8:30 a\.m\. \(ET\) ([A-Za-z]+), ({HEADING_DATE})")
NUMBER = r"[+-]?\d+\.\d"
ANNUAL_RATE = "(percent change from previous quarter at annual rate"
UNREADABLE = (ArithmeticError, IndexError, KeyError, OSError, PyPdfError, TypeError, ValueError)


def schedule_clock(day):
    return datetime.combine(day, time(8, 30), EASTERN).astimezone(UTC)


def dated_pdf(day):
    return f"{INDEX}/prod2_{day:%m%d%Y}.pdf"


def index_pdf(body):
    links = [
        urljoin(INDEX, link["href"])
        for link in BeautifulSoup(body, "html.parser").select("a[href]")
        if link.get_text(" ", strip=True) == "Productivity and Costs"
    ]
    if len(links) != 1:
        raise ValueError("Expected one Productivity and Costs link in the DOL index")
    return links[0]


def quarter_parts(quarter):
    return ORDINALS[int(quarter[-1]) - 1], quarter[:4]


def quarter_label(quarter):
    ordinal, year = quarter_parts(quarter)
    return f"{ordinal}-quarter {year}"


def table(pages, title):
    matches = [
        (number, lines[i + 1 :])
        for number, lines in enumerate(pages, 1)
        for i, line in enumerate(lines)
        if line == title
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one table titled {title}")
    number, following = matches[0]
    end = next((i for i, line in enumerate(following) if line.startswith("Table ")), len(following))
    lines = following[:end]
    if not lines or not lines[0].startswith(ANNUAL_RATE):
        raise ValueError("Productivity table uses an unexpected rate basis")
    return number, lines


def rates(line, label):
    if not line.startswith(label + " "):
        raise ValueError(f"Expected the {label} row")
    values = line.removeprefix(label).split()
    if len(values) != len(FIELDS) or any(re.fullmatch(NUMBER, item) is None for item in values):
        raise ValueError(f"The {label} row must have six published rates")
    return dict(zip(FIELDS, values, strict=True))


def nonfarm_row(lines, label):
    matches = [i for i, line in enumerate(lines) if line.startswith(label + " ")]
    if len(matches) != 1:
        raise ValueError(f"Expected one {label} row")
    return matches[0]


def previously_published(pages, quarter):
    prefix = "Table B1. Labor productivity growth and related measures"
    _, lines = table(
        pages,
        f"{prefix} - revised and previously published {quarter_label(quarter)}",
    )
    row = nonfarm_row(lines, "Nonfarm business Revised")
    return {
        "revised": rates(lines[row], "Nonfarm business Revised"),
        "previously_published": rates(lines[row + 1], "Previously published"),
    }


def headline_rates(cover):
    values = {}
    for field, label in (
        ("productivity", "Nonfarm business sector labor productivity"),
        ("unit_labor_costs", "Unit labor costs in the nonfarm business sector"),
    ):
        match = re.search(rf"{label} (increased|decreased) ({NUMBER}) percent", cover)
        if match is None:
            if re.search(rf"{label} (?:was|were) unchanged", cover) is None:
                raise ValueError(f"Missing nonfarm {field} headline")
            values[field] = "0.0"
        else:
            direction, value = match.groups()
            values[field] = f"-{value}" if direction == "decreased" else value
    return values


def parse_pdf(body, quarter, kind, day):
    pages = [
        [
            " ".join(line.split()).replace("−", "-")
            for line in page.extract_text().splitlines()
            if line.strip()
        ]
        for page in PdfReader(BytesIO(body)).pages
    ]
    cover = " ".join(pages[0])
    ordinal, year = quarter_parts(quarter)
    period = f"{ordinal.title()} Quarter"
    if ordinal == "fourth":
        period += " and Annual Averages"
    edition = f"{period} {year}, {kind.title()}"
    clock = CLOCK.search(cover)
    release_id = re.search(rf"\bUSDL {day:%y}-\d{{4}}\b", cover)
    if (
        "PRODUCTIVITY AND COSTS " + edition not in cover
        or "seasonally adjusted annualized rates" not in cover
        or clock is None
        or long_date(clock[2]) != day
        or clock[1] != day.strftime("%A")
        or release_id is None
    ):
        raise ValueError(
            "Productivity PDF edition, units or embargo clock differs from the schedule"
        )
    prefix = "Table A1. Labor productivity growth and related measures"
    page, lines = table(pages, f"{prefix} - {kind} {quarter_label(quarter)}")
    result = rates(
        lines[nonfarm_row(lines, "Nonfarm business Previous quarter")],
        "Nonfarm business Previous quarter",
    )
    if any(Decimal(result[key]) != Decimal(value) for key, value in headline_rates(cover).items()):
        raise ValueError("Productivity PDF headline disagrees with Table A1")
    report = {
        "reference_quarter": quarter,
        "edition": kind,
        "scheduled_at_utc": schedule_clock(day).isoformat(),
        "release_id": release_id[0],
        "annualized_quarterly_percent": result,
        "nonfarm_table_page": page,
    }
    if kind == "revised":
        comparison = previously_published(pages, quarter)
        if result != comparison["revised"]:
            raise ValueError("Productivity Tables A1 and B1 disagree about the revised rates")
        report["previously_published"] = comparison["previously_published"]
    return report, pages


def revision(preliminary, revised):
    prior = preliminary["annualized_quarterly_percent"]
    current = revised["annualized_quarterly_percent"]
    if (
        preliminary["reference_quarter"] != revised["reference_quarter"]
        or preliminary["edition"] != "preliminary"
        or revised["edition"] != "revised"
        or revised["previously_published"] != prior
        or preliminary["scheduled_at_utc"] >= revised["scheduled_at_utc"]
    ):
        raise ValueError("Productivity B1 prior rates disagree with the matched initial edition")
    return {key: str(Decimal(current[key]) - Decimal(prior[key])) for key in FIELDS}


def audit(folder, *, fetch=False):
    def one(quarter, kind, day):
        body, source = read_source(folder, f"prod2-{day:%m%d%Y}", dated_pdf(day), fetch=fetch)
        report, pages = parse_pdf(body, quarter, kind, day)
        return quarter, kind, {**report, "original_publication_at_utc": None, "pdf": source}, pages

    jobs = [
        (quarter, kind, day)
        for quarter, days in EDITIONS.items()
        for kind, day in zip(("preliminary", "revised"), days, strict=True)
        if quarter != "2026Q3" or kind == "preliminary"
    ]
    quarters = {quarter: {} for quarter in EDITIONS}
    benchmark = None
    with ThreadPoolExecutor(max_workers=3) as pool:
        for quarter, kind, report, pages in pool.map(lambda args: one(*args), jobs):
            quarters[quarter][kind] = report
            if kind == "revised":
                quarters[quarter]["revision_percentage_points"] = revision(
                    quarters[quarter]["preliminary"], report
                )
            if quarter == "2026Q3" and kind == "preliminary":
                benchmark = previously_published(pages, "2026Q2")
    if (
        benchmark is None
        or benchmark["previously_published"]
        != quarters["2026Q2"]["revised"]["annualized_quarterly_percent"]
    ):
        raise ValueError("The November benchmark's prior Q2 row differs from the September edition")
    return {
        "scope": "bls_productivity_and_costs_vintages_v1",
        "release_calendar": BLS_CALENDAR,
        "verified_pairs": sum("revised" in rows for rows in quarters.values()),
        "quarters": quarters,
        "separate_november_update_to_second_quarter": benchmark,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        folder = _check(args.archive, collection=True)
        print(json.dumps(audit(folder, fetch=args.fetch), indent=2, allow_nan=False))
        return 0
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
