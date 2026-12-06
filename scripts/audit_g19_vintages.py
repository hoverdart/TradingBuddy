"""Verify original G.19 revolving-credit vintages against the Fed release calendar."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from audit_eia_crude_inventory import EASTERN, HEADING_DATE, long_date, read_source
from audit_opening_treasury_release_calendar import monthly_archive
from bs4 import BeautifulSoup
from public_http_receipt import stamp
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from tradingbuddy.data.access import _check

TITLE = "G.19 - Consumer Credit"
BOARD = "https://www.federalreserve.gov/releases/g19/"
CURRENT = BOARD + "current/default.htm"
FRONT_TABLE = "Consumer Credit Outstanding"
GROUPS = {
    "annualized_growth_percent": "Total percent change (annual rate)",
    "annualized_flow_billions": "Total flow (annual rate)",
}
RELEASE_DATE = re.compile(rf"Release Date\s*\*\s*:\s*({HEADING_DATE})")
PDF_CLOCK = re.compile(
    r"G\.19 Consumer Credit For release at (\d{1,2}(?::\d{2})? [ap]\.m\.) \(Eastern Time\)"
)
NUMBER = re.compile(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)\.\d+")
UNREADABLE = (ArithmeticError, IndexError, KeyError, OSError, PyPdfError, TypeError, ValueError)


def prior_month(month):
    return (month.replace(day=1) - timedelta(days=1)).replace(day=1)


def reference_month(release):
    return prior_month(prior_month(release.astimezone(EASTERN).date()))


def dated_url(release):
    return BOARD + f"{release.astimezone(EASTERN):%Y%m%d}/"


def unique(nodes, description):
    if len(nodes) != 1:
        raise ValueError(f"Expected one G.19 {description}")
    return nodes[0]


def label(node):
    return " ".join(
        value.strip()
        for value in node.find_all(string=True)
        if value.strip() and value.find_parent("sup") is None
    )


def month_column(table, month, edition_flag):
    years, names = table.select("tr")[:2]
    headers = names.select("th[id]")
    header = unique(
        [item for item in headers if label(item) == f"{month:%b}"], f"{month:%B %Y} column"
    )
    flag = unique(header.select("sup"), f"{month:%B %Y} vintage flag")
    if flag.get_text(strip=True) != edition_flag:
        raise ValueError(f"Unexpected G.19 vintage flag for {month:%B %Y}")
    year_labels = [
        node.get_text(strip=True)
        for node in years.find_all(["td", "th"], recursive=False)
        for _ in range(int(node.get("colspan", 1)))
    ]
    if len(year_labels) != len(headers) + 1:
        raise ValueError("G.19 year header spans do not cover the monthly columns")
    (year_id,) = header["headers"]
    linked = years.find("th", id=year_id)
    ranked = year_labels[headers.index(header) + 1]
    return header["id"], {
        "expected_year": str(month.year),
        "displayed_year": ranked,
        "linked_year": linked.get_text(strip=True) if linked is not None else None,
    }


def revolving_row(table, group_label):
    section_headers = table.select("th[id]")
    groups = [node for node in section_headers if label(node) == group_label]
    parent = unique(groups, group_label + " row header")
    rows = [
        node
        for node in section_headers
        if node.get_text(strip=True) == "Revolving" and node.get("headers") == [parent["id"]]
    ]
    return parent["id"], unique(rows, "revolving series row")


def numeric_value(row, group_id, column):
    values = row.find_parent("tr").find_all("td", recursive=False)
    fields = {group_id, row["id"], column}
    cell = unique(
        [node for node in values if fields <= set(node.get("headers", []))], "series value"
    )
    raw = cell.get_text(strip=True).replace("−", "-")
    if NUMBER.fullmatch(raw) is None:
        raise ValueError("G.19 series value is missing or not a decimal")
    return str(Decimal(raw.replace(",", "")))


def parse_release(body, scheduled):
    page = BeautifulSoup(body, "html.parser")
    expected = reference_month(scheduled)
    release = unique(page.select("div.dates"), "publication date label")
    date_match = RELEASE_DATE.fullmatch(release.get_text(" ", strip=True))
    if date_match is None or long_date(date_match[1]) != scheduled.astimezone(EASTERN).date():
        raise ValueError("G.19 publication date differs from the calendar")
    heading = unique(page.select("h4"), "reference month heading")
    if heading.get_text(" ", strip=True) != f"{expected:%B %Y}":
        raise ValueError("G.19 reference month differs from the expected edition")
    table = unique(page.select(f'table[title="{FRONT_TABLE}"]'), "seasonally adjusted table")
    units = table.find_previous_sibling()
    if (
        units is None
        or units.get_text(" ", strip=True)
        != "Seasonally adjusted. Billions of dollars except as noted."
    ):
        raise ValueError("G.19 front table does not declare the expected seasonal basis and units")
    prior = prior_month(expected)
    columns = {
        "current": month_column(table, expected, "p"),
        "prior": month_column(table, prior, "r"),
    }
    report = {
        "reference_month": expected.strftime("%Y-%m"),
        "prior_month": prior.strftime("%Y-%m"),
        "html_year_headers": {key: years for key, (_, years) in columns.items()},
    }
    for name, group in GROUPS.items():
        parent, row = revolving_row(table, group)
        report[name] = {key: numeric_value(row, parent, col) for key, (col, _) in columns.items()}
    return report


def parse_pdf(body, scheduled):
    page = PdfReader(BytesIO(body)).pages[0]
    if page.rotation:
        page.transfer_rotation_to_content()
    lines = [
        " ".join(line.split())
        for line in page.extract_text(extraction_mode="layout").splitlines()
        if line.strip()
    ]
    local = scheduled.astimezone(EASTERN)
    expected = reference_month(scheduled)
    prior = prior_month(expected)
    head = PDF_CLOCK.fullmatch(lines[0])
    if head is None:
        raise ValueError("G.19 PDF has no printed Eastern release time")
    clock = head[1].replace(".", "")
    if datetime.strptime(clock, "%I:%M %p" if ":" in clock else "%I %p").time() != local.time():
        raise ValueError("G.19 PDF release time differs from the calendar")
    date_line = re.fullmatch(rf"{expected:%B %Y} ({HEADING_DATE})", lines[1])
    if date_line is None or long_date(date_line[1]) != local.date():
        raise ValueError("G.19 PDF date or reference month differs from the calendar")
    units_index = lines.index("Seasonally adjusted. Billions of dollars except as noted.")
    if not lines[units_index - 1].startswith(FRONT_TABLE):
        raise ValueError("G.19 PDF has no matching seasonally adjusted front table")
    years = lines[units_index + 1].split()
    columns = lines[units_index + 2].split()
    if (
        years[-1] != str(expected.year)
        or str(prior.year) not in years
        or columns[-2:] != [f"{prior:%b}r", f"{expected:%b}p"]
    ):
        raise ValueError("G.19 PDF monthly columns or vintage flags differ")
    result = {}
    for key, group in GROUPS.items():
        row = unique(
            [i for i, line in enumerate(lines) if line.startswith(group)], f"PDF {group} section"
        )
        name, *values = lines[row + 1].split()
        if (
            name != "Revolving"
            or len(values) != len(columns)
            or not all(map(NUMBER.fullmatch, values))
        ):
            raise ValueError("G.19 PDF revolving row does not match the front table")
        result[key] = {
            period: str(Decimal(value.replace(",", "")))
            for period, value in zip(("prior", "current"), values[-2:], strict=True)
        }
    return result


def corroborate(body, pdf, scheduled):
    html = parse_release(body, scheduled)
    print_values = parse_pdf(pdf, scheduled)
    if any(
        Decimal(value) != Decimal(print_values[key][period])
        for key in GROUPS
        for period, value in html[key].items()
    ):
        raise ValueError("G.19 HTML and PDF disagree on revolving credit")
    return html


def issue_month(folder, month, *, fetch):
    calendar, receipt = monthly_archive(folder, month, fetch=fetch, release_name=TITLE)
    (scheduled,) = calendar.values()
    return scheduled, receipt


def audit(folder, *, fetch=False):
    def edition(month):
        entry = {"calendar_month": f"{month:%Y-%m}"}
        try:
            scheduled, calendar = issue_month(folder, month, fetch=fetch)
            entry.update(
                scheduled_release_at_utc=scheduled.isoformat(),
                calendar=calendar,
                original_publication_at_utc=None,
            )
            if month.month == 12:
                return {
                    **entry,
                    "status": "scheduled",
                    "reference_month": f"{reference_month(scheduled):%Y-%m}",
                }
            key = scheduled.astimezone(EASTERN).strftime("%Y%m%d")
            body, source = read_source(folder, key, dated_url(scheduled), fetch=fetch)
            pdf, pdf_source = read_source(
                folder, key + "-pdf", dated_url(scheduled) + "g19.pdf", fetch=fetch
            )
            entry.update(
                source=source,
                pdf=pdf_source,
                local_archive_retrieved_by_utc=max(
                    stamp(source["received_at_utc"]),
                    stamp(pdf_source["received_at_utc"]),
                    stamp(calendar["retrieved_at_utc"]),
                ).isoformat(),
            )
            return {**entry, **corroborate(body, pdf, scheduled), "status": "verified"}
        except UNREADABLE as error:
            return {**entry, "status": "unverified", "reason": str(error)}

    with ThreadPoolExecutor(max_workers=3) as pool:
        editions = list(pool.map(edition, (date(2026, month, 1) for month in range(1, 13))))
    verified = {row["reference_month"]: row for row in editions if row["status"] == "verified"}
    revisions = {}
    for row in verified.values():
        prior = verified.get(row["prior_month"])
        if prior is not None:
            revisions[row["prior_month"]] = {
                key: {"first": prior[key]["current"], "next": row[key]["prior"]} for key in GROUPS
            }
    return {
        "scope": "fed_g19_as_released_revolving_credit_v1",
        "expected_dated_editions": 11,
        "verified_dated_editions": len(verified),
        "editions": editions,
        "next_edition_revisions": revisions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    report = audit(_check(args.archive, collection=True), fetch=args.fetch)
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(any(row["status"] == "unverified" for row in report["editions"]))


if __name__ == "__main__":
    raise SystemExit(main())
