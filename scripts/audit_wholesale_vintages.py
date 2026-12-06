"""Match Census advance wholesale inventory estimates to the full release edition."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin

from audit_eia_crude_inventory import EASTERN, HEADING_DATE, long_date, read_source
from bs4 import BeautifulSoup
from public_http_receipt import stamp
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from tradingbuddy.data.access import _check

CENSUS = "https://www.census.gov/"
CALENDAR = CENSUS + "economic-indicators/calendar-listview-2026.html"
ADVANCE_INDEX = CENSUS + "econ/indicators/historical_data.html"
FULL_INDEX = CENSUS + "wholesale/data/historical_releases.html"
CURRENT_PAGE = CENSUS + "wholesale/current/index.html"
CURRENT_PDF = CENSUS + "wholesale/pdf/mwts/currentwhl.pdf"
ADVANCE_TITLE = "Advance Economic Indicators Report (International Trade, Retail, & Wholesale)"
FULL_TITLE = "Monthly Wholesale Trade: Sales and Inventories"
RELEASE_TITLES = {"advance": ADVANCE_TITLE, "full": FULL_TITLE}
PDF_HEADINGS = {
    "advance": "MONTHLY ADVANCE ECONOMIC INDICATORS REPORT",
    "full": FULL_TITLE.upper(),
}
TABLES = {
    "advance": "Table 2. Levels and Percent Changes for Inventories",
    "full": "Table 1. Estimates of Monthly Sales, Inventories, and Inventories/Sales Ratios",
}
ROOTS = {
    "advance": CENSUS + "econ/indicators/2026/advance_report26",
    "full": "https://www2.census.gov/wholesale/pdf/mwts/historic/mwts_2026",
}
INDEXES = {"advance": ADVANCE_INDEX, "full": FULL_INDEX}
PRINT_DATE = re.compile(
    rf"FOR RELEASE AT (\d{{1,2}}:\d{{2}} [AP]M) (EST|EDT), ([A-Z]+), ({HEADING_DATE})"
)
VALUE = r"([\d,]+\.\d)"
UNREADABLE = (ArithmeticError, IndexError, KeyError, OSError, PyPdfError, TypeError, ValueError)
LATEST_FULL = date(2026, 9, 1)
BENCHMARK_DATE = date(2026, 10, 26)


def calendar_editions(body):
    editions = {kind: {} for kind in RELEASE_TITLES}
    by_title = {title: kind for kind, title in RELEASE_TITLES.items()}
    for row in BeautifulSoup(body, "html.parser").select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.select("th,td")]
        if not cells or cells[0] not in by_title:
            continue
        title, day, clock, period, code, period_code = cells
        month = datetime.strptime(period, "%B %Y").date()
        target = editions[by_title[title]]
        if month in target or period_code != f"A{month:%Y%m}":
            raise ValueError("Duplicate or inconsistent wholesale release calendar row")
        if day == "Suspended":
            target[month] = None
            continue
        scheduled = datetime.combine(
            long_date(day), datetime.strptime(clock, "%I:%M %p").time(), EASTERN
        )
        if code != f"A{scheduled:%Y%m%d%H%M}":
            raise ValueError("Wholesale schedule identifier disagrees with its release clock")
        target[month] = scheduled
    return editions


def archive_links(body, kind):
    links = {}
    root = ROOTS[kind]
    for link in BeautifulSoup(body, "html.parser").select("a[href]"):
        url = urljoin(INDEXES[kind], link["href"])
        label = link.get_text(" ", strip=True)
        match = re.fullmatch(r"(0[1-9]|1[0-2])\.pdf", url.removeprefix(root))
        if not label or not url.startswith(root) or match is None:
            continue
        month = date(2026, int(match[1]), 1)
        if label != f"{month:%B %Y}":
            raise ValueError("Wholesale archive label disagrees with its PDF month")
        links[month] = url
    return links


def cover_fields(text, month, kind):
    if kind == "advance":
        patterns = {
            "inventory": rf"Wholesale inventories for {month:%B}, .*?\$" + VALUE + r" billion"
        }
    else:
        patterns = {
            "sales": rf"{month:%B %Y} sales of merchant wholesalers, .*?\$" + VALUE + r" billion",
            "inventory": r"Total inventories of merchant wholesalers, .*?\$" + VALUE + r" billion",
        }
    result = {}
    for field, pattern in patterns.items():
        match = re.search(pattern, text)
        if match is None:
            raise ValueError(f"Missing wholesale {field} headline")
        result[field] = Decimal(match[1].replace(",", ""))
    return result


def covers_table(headline, values):
    for field, expected in headline.items():
        printed = Decimal(values[f"{field}_current_millions"]) / 1000
        if printed.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) != expected:
            raise ValueError(f"Wholesale {field} headline disagrees with the adjusted table")


def table_document(doc, kind):
    for page_number, page in enumerate(doc.pages, start=1):
        lines = [
            " ".join(line.split())
            for line in page.extract_text(extraction_mode="layout").splitlines()
            if line.strip()
        ]
        for i, line in enumerate(lines):
            if line.startswith(TABLES[kind]):
                return page_number, lines[i:]
    raise ValueError(f"Missing wholesale {kind} PDF table")


def adjusted_values(lines, month, kind):
    adj = next((i for i, line in enumerate(lines) if re.fullmatch(r"Adjusted\s*\d*", line)), None)
    unadj = next(
        (
            i
            for i, line in enumerate(lines)
            if line in {"Not Adjusted", "Not Adjusted Sales to date"}
        ),
        None,
    )
    if adj is None or unadj is None or adj >= unadj:
        raise ValueError("Wholesale table is missing its adjusted or unadjusted section")
    header = " ".join(lines[:adj])
    if "millions of dollars" not in header:
        raise ValueError("Wholesale table does not declare adjusted values in millions")
    prior = (month - timedelta(days=1)).replace(day=1)
    year_back = month.replace(year=month.year - 1)
    if kind == "advance":
        labels = f"{month:%B} {prior:%B} {year_back:%B}"
        years = f"{month.year} {prior.year} {year_back.year}"
        if (
            f"Monthly Percent change {labels} " not in header
            or years not in header
            or "(a) (r) (r)" not in header
        ):
            raise ValueError("Unexpected advance wholesale month or vintage columns")
        rows = [
            re.fullmatch(r"Merchant wholesale\s*2?\s*trade, total\s+(.+)", line)
            for line in lines[adj + 1 : unadj]
        ]
        (row,) = [row for row in rows if row is not None]
        values = row[1].split()
        if len(values) != 6:
            raise ValueError("Unexpected number of adjusted wholesale inventory columns")
        sections = {"inventory": values}
    else:
        labels = f"{month:%b} {prior:%b} {year_back:%b}"
        years = f"{month.year} {prior.year} {year_back.year}"
        normalized = re.sub(r"(?<=\b[A-Z][a-z]{2})\.(?=\s)", "", header)
        if (
            normalized.count(labels) < 2
            or header.count(years) < 2
            or header.count("(p) (r) (r)") < 2
        ):
            raise ValueError("Unexpected full wholesale sales or inventory month columns")
        (row,) = [line for line in lines[adj + 1 : unadj] if line.startswith("42 U.S. Total ")]
        values = row.removeprefix("42 U.S. Total ").split()
        if len(values) < 13:
            raise ValueError("Unexpected number of adjusted full wholesale columns")
        sections = {"sales": values[:6], "inventory": values[6:12]}
    result = {}
    for key, (current, previous, previous_year, change, _, _) in sections.items():
        if not all(
            re.fullmatch(r"[\d,]+", value) for value in (current, previous, previous_year)
        ) or not re.fullmatch(r"[+-]?\d+\.\d", change):
            raise ValueError("Wholesale level and percent columns disagree with their units")
        result.update(
            {
                f"{key}_current_millions": int(current.replace(",", "")),
                f"{key}_prior_millions": int(previous.replace(",", "")),
                f"{key}_month_change_percent": str(Decimal(change)),
            }
        )
    return result


def parse_pdf(body, month, scheduled, kind):
    doc = PdfReader(BytesIO(body))
    front = " ".join(doc.pages[0].extract_text().split())
    release = PRINT_DATE.search(front)
    local = scheduled.astimezone(EASTERN)
    if release is None or (
        release[1] != local.strftime("%I:%M %p").lstrip("0")
        or release[2] != local.tzname()
        or release[3] != local.strftime("%A").upper()
        or long_date(release[4].title()) != local.date()
    ):
        raise ValueError("Wholesale PDF release clock differs from the calendar")
    edition = re.search(
        rf"{PDF_HEADINGS[kind]}, {month:%B %Y} Release Number:\s*(CB\d{{2}}-\d+)",
        front,
        re.IGNORECASE,
    )
    if edition is None:
        raise ValueError("Wholesale PDF title differs from the expected edition")
    number, lines = table_document(doc, kind)
    result = adjusted_values(lines, month, kind)
    covers_table(cover_fields(front, month, kind), result)
    return {"release_number": edition[1], "adjusted_table_page": number, **result}


def corroborate_full(page, month, scheduled, result):
    soup = BeautifulSoup(page, "html.parser")
    headings = {node.get_text(" ", strip=True) for node in soup.select("h2,h4")}
    local = scheduled.astimezone(EASTERN)
    if (
        f"Monthly Wholesale Trade Report: {month:%B %Y}" not in headings
        or f"FOR IMMEDIATE RELEASE: {local:%A, %B} {local.day}, {local.year}" not in headings
        or not any(
            urljoin(CURRENT_PAGE, link["href"]) == CURRENT_PDF for link in soup.select("a[href]")
        )
    ):
        raise ValueError("The current wholesale page does not identify the expected PDF edition")
    covers_table(cover_fields(" ".join(soup.stripped_strings), month, "full"), result)


def inventory_revision(advance, full):
    return {
        "inventory_change_millions": full["inventory_current_millions"]
        - advance["inventory_current_millions"],
        "prior_inventory_change_millions": full["inventory_prior_millions"]
        - advance["inventory_prior_millions"],
        "inventory_month_change_percentage_points": str(
            Decimal(full["inventory_month_change_percent"])
            - Decimal(advance["inventory_month_change_percent"])
        ),
    }


def audit(folder, *, fetch=False):
    calendar_body, calendar = read_source(folder, "calendar", CALENDAR, fetch=fetch)
    schedules = calendar_editions(calendar_body)
    links = {}
    indexes = {}
    for kind, url in INDEXES.items():
        body, indexes[kind] = read_source(folder, f"{kind}-index", url, fetch=fetch)
        links[kind] = archive_links(body, kind)

    def one(month):
        result = {}
        for kind in RELEASE_TITLES:
            scheduled = schedules[kind][month]
            if scheduled is None:
                result[kind] = {"status": "suspended"}
                continue
            detail = {
                "scheduled_at_utc": scheduled.astimezone(UTC).isoformat(),
                "original_publication_at_utc": None,
            }
            result[kind] = detail
            if kind == "full" and month > LATEST_FULL:
                detail.update(status="scheduled")
                continue
            try:
                url = links[kind].get(month)
                if url is None and kind == "full" and month == LATEST_FULL:
                    page, discovery = read_source(
                        folder, "full-press-page", CURRENT_PAGE, fetch=fetch
                    )
                    pdf, source = read_source(folder, "full-current", CURRENT_PDF, fetch=fetch)
                    values = parse_pdf(pdf, month, scheduled, kind)
                    corroborate_full(page, month, scheduled, values)
                else:
                    if url is None:
                        raise ValueError("No dated release PDF in the Census archive index")
                    discovery = indexes[kind]
                    pdf, source = read_source(folder, f"{kind}-{month:%Y-%m}", url, fetch=fetch)
                    values = parse_pdf(pdf, month, scheduled, kind)
                retrieved = max(
                    stamp(record["received_at_utc"]) for record in (source, discovery, calendar)
                )
                detail.update(
                    status="verified",
                    **values,
                    pdf=source,
                    discovery=discovery,
                    local_archive_retrieved_by_utc=retrieved.isoformat(),
                )
            except UNREADABLE as error:
                detail.update(status="unverified", reason=str(error))
        advance, full = (result[key] for key in ("advance", "full"))
        if advance["status"] == full["status"] == "verified":
            if not schedules["advance"][month] < schedules["full"][month]:
                raise ValueError("Wholesale full release does not follow its advance release")
            result["revision"] = {
                **inventory_revision(advance, full),
                "crosses_october_annual_revision": schedules["advance"][month].date()
                < BENCHMARK_DATE
                <= schedules["full"][month].date(),
            }
        return f"{month:%Y-%m}", result

    with ThreadPoolExecutor(max_workers=3) as pool:
        months = dict(pool.map(one, (date(2026, month, 1) for month in range(1, 11))))
    return {
        "scope": "census_wholesale_advance_and_full_vintages_v1",
        "calendar": calendar,
        "archive_indexes": indexes,
        "verified_pairs": sum("revision" in row for row in months.values()),
        "months": months,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    report = audit(_check(args.archive, collection=True), fetch=args.fetch)
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(
        any(
            row[kind]["status"] == "unverified"
            for row in report["months"].values()
            for kind in RELEASE_TITLES
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
