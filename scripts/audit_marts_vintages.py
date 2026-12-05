"""Verify advance retail-sales PDF vintages and revisions against the Census calendar."""

import argparse
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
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
INDEX = CENSUS + "retail/marts/historic_releases.html"
CALENDAR = CENSUS + "economic-indicators/calendar-listview-2026.html"
CURRENT_PAGE = CENSUS + "retail/sales.html"
CURRENT_PDF = CENSUS + "retail/marts/www/marts_current.pdf"
ARCHIVE_URL = "https://www2.census.gov/retail/releases/historical/marts/"
TITLE = "Advance Monthly Sales for Retail and Food Services"
MONTH_TEXT = r"[A-Za-z]+ \d{4}"
RELEASE = re.compile(
    rf"FOR RELEASE AT (\d{{1,2}}:\d{{2}} [AP]M) (EST|EDT), ([A-Z]+), ({HEADING_DATE}) "
    rf"{TITLE.upper()}, ({MONTH_TEXT}) Release Number:\s*(CB\d{{2}}-\d+)"
)
HEADLINE = re.compile(
    rf"Advance estimates of U\.S\. retail and food services sales for ({MONTH_TEXT}), "
    r"adjusted for seasonal variation and holiday and trading-day differences, but not for "
    r"price changes, were \$([\d,.]+) billion, (up|down) (\d+\.\d) percent "
    r"\(±\s*(\d+\.\d) percent\)\*? from the previous month"
)
NUMBER = re.compile(r"(?<!\S)-?\d+\.\d(?!\S)")


def calendar_releases(body):
    result = {}
    for row in BeautifulSoup(body, "html.parser").select("tr"):
        values = [cell.get_text(" ", strip=True) for cell in row.select("th,td")]
        if not values or values[0] != TITLE:
            continue
        _, day, minute, period, release_code, period_code = values
        month = datetime.strptime(period, "%B %Y").date()
        release = datetime.combine(
            long_date(day), datetime.strptime(minute, "%I:%M %p").time(), EASTERN
        )
        if (
            month in result
            or release_code != f"A{release:%Y%m%d%H%M}"
            or period_code != f"A{month:%Y%m}"
        ):
            raise ValueError("Duplicate or inconsistent MARTS calendar row")
        result[month] = release
    return result


def archive_links(body):
    result = {}
    for link in BeautifulSoup(body, "html.parser").select("a[href]"):
        url = urljoin(INDEX, link["href"])
        match = re.fullmatch(r"adv26(0[1-9]|1[0-2])\.pdf", url.removeprefix(ARCHIVE_URL))
        if not url.startswith(ARCHIVE_URL) or match is None:
            continue
        month = date(2026, int(match[1]), 1)
        label = link.get_text(" ", strip=True) or link.get("title", "")
        if not label.startswith(f"{month:%B %Y}"):
            raise ValueError("MARTS archive label disagrees with its PDF month")
        result[month] = url
    return result


def summarized_headline(front, month):
    if re.search(
        rf"sales for {month:%B %Y}, .*? virtually unchanged from the previous month", front
    ):
        return {"front_page_monthly_change_status": "reported_virtually_unchanged"}
    match = HEADLINE.search(front)
    if match is None or match[1] != f"{month:%B %Y}":
        raise ValueError("MARTS cover did not identify the nominal advance headline")
    value = Decimal(match[4]) * (-1 if match[3] == "down" else 1)
    return {
        "front_page_monthly_change_status": "reported_numeric",
        "front_page_sales_billions": match[2].replace(",", ""),
        "front_page_monthly_change_percent": str(value),
        "front_page_margin_percentage_points": match[5],
    }


def table_changes(lines, month):
    table_start = next(
        index
        for index, line in enumerate(lines)
        if line.startswith("Table 2. Estimated Change in Monthly Sales")
    )
    section = lines[table_start:]
    retail = section.index("Retail & food services,")
    header = " ".join(section[:retail])
    previous = (month - timedelta(days=1)).replace(day=1)
    vintages = (
        rf"\b{month:%b}\.? {month.year} Advance {previous:%b}\.? {previous.year} Preliminary\b"
    )
    bases = (
        previous,
        month.replace(year=month.year - 1),
        previous - timedelta(days=1),
        previous.replace(year=previous.year - 1),
    )
    comparisons = r"\b" + " ".join(rf"{day:%b}\.? {day.year}" for day in bases) + r"\b"
    if (
        "Estimates are shown as percents" not in header
        or not re.search(vintages, header)
        or not re.search(comparisons, header)
        or "(p) (r) (r) (r)" not in header
    ):
        raise ValueError("MARTS Table 2 did not identify its monthly-change columns")
    headline, ex_auto = section[retail + 1 : retail + 3]
    if not headline.startswith("total ") or not ex_auto.startswith(
        "Total (excl. motor vehicle & parts)"
    ):
        raise ValueError("MARTS totals are missing or out of order")
    total_values = NUMBER.findall(headline.replace("−", "-"))
    ex_auto_values = NUMBER.findall(ex_auto.replace("−", "-"))
    if len(total_values) != 6 or len(ex_auto_values) != 6:
        raise ValueError("MARTS Table 2 does not have six numeric total columns")
    current_total, _, prior_total, *_ = total_values
    current_ex_auto, _, prior_ex_auto, *_ = ex_auto_values
    return {
        "headline_current_monthly_change_percent": current_total,
        "headline_prior_monthly_change_percent": prior_total,
        "ex_auto_current_monthly_change_percent": current_ex_auto,
        "ex_auto_prior_monthly_change_percent": prior_ex_auto,
    }


def parse_release(body, month, scheduled):
    doc = PdfReader(BytesIO(body))
    front = " ".join(doc.pages[0].extract_text().split())
    label = RELEASE.search(front)
    if label is None or (
        label[1] != scheduled.strftime("%I:%M %p").lstrip("0")
        or label[2] != scheduled.tzname()
        or label[3] != scheduled.strftime("%A").upper()
        or long_date(label[4].title()) != scheduled.date()
        or label[5] != f"{month:%B %Y}".upper()
    ):
        raise ValueError("MARTS PDF label differs from the calendar date, time or report month")
    for number, page in enumerate(doc.pages, start=1):
        lines = [
            " ".join(line.split())
            for line in page.extract_text(extraction_mode="layout").splitlines()
        ]
        if any(line.startswith("Table 2. Estimated Change in Monthly Sales") for line in lines):
            changes = table_changes(lines, month)
            headline = summarized_headline(front, month)
            current = headline.get("front_page_monthly_change_percent")
            if current is not None and Decimal(current) != Decimal(
                changes["headline_current_monthly_change_percent"]
            ):
                raise ValueError("MARTS Table 2 headline disagrees with the cover")
            return {"release_number": label[6], "table_2_page": number, **headline, **changes}
    raise ValueError("MARTS PDF has no Table 2")


def parse_rolling_release(page, pdf, month, scheduled):
    sales_page = BeautifulSoup(page, "html.parser")
    if not any(
        urljoin(CURRENT_PAGE, link["href"]) == CURRENT_PDF for link in sales_page.select("a[href]")
    ):
        raise ValueError("The Census sales page does not link the rolling MARTS PDF")
    live_headline = summarized_headline(" ".join(sales_page.stripped_strings), month)
    values = parse_release(pdf, month, scheduled)
    if any(values[key] != value for key, value in live_headline.items()):
        raise ValueError("The Census sales page and its rolling PDF headline disagree")
    return values


def audit(folder, through, *, fetch=False):
    index, catalog = read_source(folder, "archive-index", INDEX, fetch=fetch)
    timetable, calendar = read_source(folder, "release-calendar", CALENDAR, fetch=fetch)
    links = archive_links(index)
    expected = {
        month: slot
        for month, slot in calendar_releases(timetable).items()
        if date(2026, 1, 1) <= month <= through
    }
    if len(expected) != through.month:
        raise ValueError("The official calendar does not cover every requested 2026 data month")
    editions = {}
    for month, slot in sorted(expected.items()):
        label = month.strftime("%Y-%m")
        url = links.get(month)
        detail = {"scheduled_release_utc": slot.astimezone(UTC).isoformat()}
        try:
            page = None
            if url is None and month != through:
                raise ValueError("No dated archive entry for the scheduled data month")
            if url is None:
                page, discovery = read_source(
                    folder, "current-sales-page", CURRENT_PAGE, fetch=fetch
                )
                source_kind = "rolling_pdf_snapshot"
                body, source = read_source(folder, "rolling-current", CURRENT_PDF, fetch=fetch)
            else:
                source_kind, discovery = "dated_archive_pdf", catalog
                body, source = read_source(folder, label, url, fetch=fetch)
            available = max(
                stamp(item["received_at_utc"]) for item in (calendar, discovery, source)
            )
            detail.update(
                source_kind=source_kind,
                pdf=source,
                discovery=discovery,
                local_archive_available_at_utc=available.isoformat(),
                publisher_actual_publication_at_utc=None,
            )
            values = (
                parse_release(body, month, slot)
                if page is None
                else parse_rolling_release(page, body, month, slot)
            )
            detail.update(status="verified", **values)
        except (ArithmeticError, KeyError, OSError, PyPdfError, TypeError, ValueError) as error:
            detail.update(status="unverified", reason=str(error))
        editions[label] = detail
    revisions = {}
    for label, row in editions.items():
        prior = (date.fromisoformat(label + "-01") - timedelta(days=1)).strftime("%Y-%m")
        previous = editions.get(prior, {})
        if row["status"] == previous.get("status") == "verified":
            revisions[prior] = {
                "revision_edition_month": label,
                "advance_ex_auto_percent": previous["ex_auto_current_monthly_change_percent"],
                "next_edition_ex_auto_percent": row["ex_auto_prior_monthly_change_percent"],
            }
    return {
        "scope": "census_marts_as_released_source_audit_v1",
        "calendar": calendar,
        "archive_index": catalog,
        "expected_editions": len(expected),
        "verified_editions": sum(row["status"] == "verified" for row in editions.values()),
        "editions": editions,
        "next_edition_revisions": revisions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--through", default=date(2026, 10, 1), type=date.fromisoformat)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    if args.through.year != 2026 or args.through.day != 1:
        parser.error("--through must be the first day of a 2026 data month")
    try:
        report = audit(_check(args.archive, collection=True), args.through, fetch=args.fetch)
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    if report["verified_editions"] != report["expected_editions"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
