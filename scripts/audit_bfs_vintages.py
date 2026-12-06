"""Verify the Census Bureau's 2026 monthly business-application editions for C28."""

import argparse
import json
import re
import subprocess
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin

import scheduled_publisher_receipts as receipts
from audit_eia_crude_inventory import EASTERN, HEADING_DATE, long_date
from audit_nyfed_household_debt_context import attempt
from bs4 import BeautifulSoup
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/census-business-formation-vintages-v1")
CENSUS = "https://www.census.gov/"
BFS = f"{CENSUS}econ/bfs/"
INDEX = f"{BFS}data/historic.html"
CALENDAR = f"{CENSUS}economic-indicators/calendar-listview-2026.html"
PRODUCT_CALENDAR = f"{BFS}release_schedule.html"
CURRENT = f"{BFS}current/index.html"
CURRENT_PDF = f"{BFS}pdf/bfs_current.pdf"
TITLE = "Business Formation Statistics"
MONTHS = tuple(date(2026, month, 1) for month in range(1, 11))
UPCOMING = date(2026, 11, 1)
LABELS = {
    "Total": "total",
    "High-Propensity": "high_propensity",
    "With Planned Wages": "planned_wages",
}
COUNT = r"\d{1,3}(?:,\d{3})*"
CHANGE = r"(?:[+-]?\d+\.\d|Z)"
UNREADABLE = (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError)


def calendar_releases(body):
    rows = [
        [" ".join(cell.stripped_strings) for cell in row.select("th,td")]
        for row in BeautifulSoup(body, "html.parser").select("tr")
    ]
    releases, other = {}, {}
    for row in rows:
        if len(row) != 6 or row[0] != TITLE:
            continue
        _, day, minute, period, release_code, period_code = row
        month = datetime.strptime(period, "%B %Y").date()
        schedule = datetime.combine(
            long_date(day), datetime.strptime(minute, "%I:%M %p").time(), EASTERN
        )
        if (
            month in releases
            or release_code != f"A{schedule:%Y%m%d%H%M}"
            or period_code != f"A{month:%Y%m}"
        ):
            raise ValueError("Duplicate or inconsistent Census business-formation calendar row")
        releases[month] = schedule
        other[month] = [
            {"title": item[0], "scheduled_time_et": item[2], "reference_period": item[3]}
            for item in rows
            if len(item) == 6 and item[0] != TITLE and item[1] == day
        ]
    return releases, other


def confirm_product_calendar(body, releases):
    page = BeautifulSoup(body, "html.parser")
    if "All releases occur at 10:00 a.m." not in " ".join(page.stripped_strings):
        raise ValueError("Business Formation Statistics calendar does not confirm the release time")
    rows = [
        [" ".join(cell.stripped_strings) for cell in row.select("td")] for row in page.select("tr")
    ]
    corroborated = set()
    for month in (*MONTHS, UPCOMING):
        clock = releases[month]
        label = month.strftime("%Y %B")
        matches = [row for row in rows if row and row[0] == label]
        if clock.strftime("%H:%M") != "10:00" or (
            matches and matches != [[label, f"{clock:%A, %B} {clock.day}, {clock.year}"]]
        ):
            raise ValueError(f"Census calendars disagree for {month:%Y-%m}")
        if matches:
            corroborated.add(month)
    if UPCOMING not in corroborated:
        raise ValueError("The BFS product calendar does not confirm the next release")
    return corroborated


def pdf_sources(index):
    page = BeautifulSoup(index, "html.parser")
    links = {}
    for month in MONTHS:
        url = f"{BFS}pdf/historic/bfs_{month:%Y}m{month:%m}.pdf"
        matches = [
            " ".join(link.stripped_strings)
            for link in page.select("a[href]")
            if urljoin(INDEX, link["href"]) == url and link.get_text(strip=True)
        ]
        if month == MONTHS[-1] and not matches:
            links["current-index"] = CURRENT
            links[f"{month:%Y-%m}"] = CURRENT_PDF
        elif matches == [f"{month:%B %Y} {TITLE} Report"]:
            links[f"{month:%Y-%m}"] = url
        else:
            raise ValueError(f"Census archive does not uniquely identify the {month:%Y-%m} PDF")
    return links


def validate_current(page, clock):
    page = BeautifulSoup(page, "html.parser")
    heading = f"FOR IMMEDIATE RELEASE: {clock:%A, %B} {clock.day}, {clock.year}"
    if not any(" ".join(node.stripped_strings) == heading for node in page.select("h4")) or not any(
        urljoin(CURRENT, node["href"]) == CURRENT_PDF for node in page.select("a[href]")
    ):
        raise ValueError(
            "Census current page does not confirm the expected release date and PDF link"
        )


def parse_table(text, month, clock):
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    introduction = " ".join(lines[:10])
    match = re.search(
        rf"({HEADING_DATE}) — The U\.S\. Census Bureau announced the following seasonally adjusted "
        rf"business application and formation statistics for ({month:%B %Y})\.",
        introduction,
    )
    if match is None or long_date(match[1]) != clock.date():
        raise ValueError("BFS PDF page does not identify the calendar release and reference month")
    prior = (month - timedelta(days=1)).replace(day=1)
    current_text, prior_text = (part.strftime("%b %Y").upper() for part in (month, prior))
    start = next(
        index for index, line in enumerate(lines) if line.startswith("U.S. Business Applications:")
    )
    end = next(index for index, line in enumerate(lines) if line.startswith("Next release:"))
    header = " ".join(lines[start - 1 : start + 2])
    if not lines[start].startswith(f"U.S. Business Applications: {current_text}") or not re.search(
        rf"{current_text} / (?:U\.S\. Business Applications: {current_text} )?{prior_text}", header
    ):
        raise ValueError("BFS PDF does not show the expected national month-over-month columns")
    glimpse = lines.index("Business Applications - At a Glance")
    results = {}
    for label, key in LABELS.items():
        compact = re.compile(rf"{label} ({COUNT}) ({CHANGE})%?°")
        national = re.compile(rf"{label} {current_text} ({COUNT})(?: {COUNT}){{4}}")
        national_change = re.compile(
            rf"{current_text} / {prior_text} ({CHANGE})%?(?: {CHANGE}%?){{4}}"
        )
        matches = [match for line in lines[start:end] if (match := compact.fullmatch(line))]
        values = [
            (match, national_change.fullmatch(lines[index + 1]))
            for index in range(glimpse + 1, len(lines) - 1)
            if (match := national.fullmatch(lines[index]))
        ]
        if len(matches) != 1 or len(values) != 1 or values[0][1] is None:
            raise ValueError(f"BFS PDF expected one compact and one national {label} row")
        count, change = matches[0].groups()
        regional_count, regional_change = (match[1] for match in values[0])
        if count != regional_count or (change.lstrip("+") != regional_change.lstrip("+")):
            raise ValueError(f"BFS PDF national and compact values disagree for {label}")
        results[key] = {
            "current_count": int(count.replace(",", "")),
            "published_monthly_change_percent": None if change == "Z" else str(Decimal(change)),
            "change_status": "below_reporting_threshold" if change == "Z" else "numeric",
        }
    return results


def parse_pdf(raw, month, clock):
    pdf = subprocess.run(
        ["pdftotext", "-f", "1", "-l", "2", "-layout", "-", "-"],
        input=raw,
        capture_output=True,
        check=True,
        timeout=10,
    )
    pages = pdf.stdout.decode().split("\f")
    front = " ".join(pages[0].split())
    label = re.match(
        rf"FOR RELEASE AT (\d{{1,2}}:\d{{2}} [AP]M) (EST|EDT), ({HEADING_DATE}) "
        rf"{TITLE.upper()}, {month:%B %Y} Release Number: (CB26-\d+)",
        front,
        re.IGNORECASE,
    )
    if label is None or (
        label[1] != clock.strftime("%I:%M %p").lstrip("0")
        or label[2] != clock.tzname()
        or long_date(label[3].title()) != clock.date()
    ):
        raise ValueError("BFS printed release clock disagrees with the Census calendar")
    tables = [
        (number, page)
        for number, page in enumerate(pages, 1)
        if "U.S. Business Applications:" in page
    ]
    if len(tables) != 1:
        raise ValueError("BFS PDF has no unique application table on its first two pages")
    ((number, table),) = tables
    return {
        "release_number": label[4],
        "application_table_pdf_page": number,
        "annual_update_printed": (
            f"annual update was applied during the {month:%B %Y} monthly release" in front
        ),
        "seasonally_adjusted_us": parse_table(table, month, clock),
    }


def sources(folder):
    record = json.loads(receipts.receipt_path(folder, "archive-index").read_bytes())
    if record["http_status"] != 200 or record["error"] is not None:
        return {}
    body, _ = verify_response(record, INDEX, stamp(record["received_at_utc"]))
    return {"calendar": CALENDAR, "product-calendar": PRODUCT_CALENDAR, **pdf_sources(body)}


def capture(folder, clock):
    receipts.capture(folder, {"archive-index": INDEX}, clock, request)
    receipts.capture(folder, sources(folder), clock, request)


def reconstruct(folder):
    urls = {"archive-index": INDEX, **sources(folder)}

    def parse(*bodies):
        pages = dict(zip(urls, bodies, strict=True))
        releases, other = calendar_releases(pages["calendar"])
        corroborated = confirm_product_calendar(pages["product-calendar"], releases)
        if "current-index" in pages:
            validate_current(pages["current-index"], releases[MONTHS[-1]])
        editions = {}
        for month in MONTHS:
            label = f"{month:%Y-%m}"
            clock = releases[month]
            editions[label] = {
                "scheduled_at_utc": clock.astimezone(UTC).isoformat(),
                "release_date_et": clock.date().isoformat(),
                "also_listed_on_product_calendar": month in corroborated,
                "other_census_releases": other[month],
                "pdf_url": urls[label],
                **parse_pdf(pages[label], month, clock),
            }
        next_release = releases[UPCOMING]
        return {
            "scope": "c28_bfs_release_source_feasibility",
            "historical_first_receipt_observed": False,
            "editions": editions,
            "next_scheduled": {
                "reference_month": f"{UPCOMING:%Y-%m}",
                "scheduled_at_utc": next_release.astimezone(UTC).isoformat(),
                "release_date_et": next_release.date().isoformat(),
                "other_census_releases": other[UPCOMING],
            },
        }

    return receipts.reconstruct(folder, urls, parse, UNREADABLE)


def verify(folder, cutoff):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed"}
    raw, available = publication
    report = json.loads(raw)
    if report != reconstruct(folder) or stamp(report["last_source_received_at_utc"]) > available:
        raise ValueError("BFS report differs from its Census receipts or publication clock")
    return {
        **report,
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("collect", "verify"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or args.as_of > clock):
        parser.error("Only verify accepts a past cutoff")
    try:
        root = checked(_check(args.root, collection=True) / ARCHIVE)
        if args.mode == "collect":
            report = receipts.preflight(root, clock, capture, reconstruct)
            name, cutoff = report["archive"], now_utc()
        else:
            name, cutoff = args.archive, args.as_of or clock
        report = verify(attempt(root, name), cutoff)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return int(report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
