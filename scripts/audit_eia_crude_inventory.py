"""Audit the EIA commercial crude inventory input for a release-day study."""

import argparse
import csv
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from io import StringIO
from pathlib import Path
from time import sleep
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from public_http_receipt import request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

WEEKLY = "https://www.eia.gov/petroleum/supply/weekly/"
INDEX = WEEKLY + "archive/"
SCHEDULE = WEEKLY + "schedule.php"
START, END = date(2026, 1, 1), date(2026, 5, 29)
EASTERN = ZoneInfo("America/New_York")
LABEL = "Commercial (Excluding SPR)"
ISSUE = re.compile(r"(\d{4})/(\d{4}_\d{2}_\d{2})/wpsr_\2\.php")
HEADING_DATE = r"[A-Za-z]+ \d{1,2}, \d{4}"
ISSUE_HEADING = re.compile(
    rf"Data for week ending ({HEADING_DATE}).*?Release Date:\s*({HEADING_DATE})"
)


def read_source(folder, name, url, *, fetch):
    path = source_path(folder / f"{name}.json")
    if fetch and not path.exists():
        sleep(1)
        record = request(url)
        if record["http_status"] != 200 or record["error"] is not None:
            observed = stamp(record["received_at_utc"]).strftime("%Y%m%dT%H%M%S%fZ")
            publish(source_path(folder / f"{name}.failed-{observed}.json"), record)
            raise ValueError(
                f"HTTP source unavailable for {name}: {record['http_status'] or record['error']}"
            )
        publish(path, record)
    record = json.loads(path.read_bytes())
    return decode_source(record, name, url, stamp(record["received_at_utc"]))


def decode_source(record, name, url, cutoff):
    body, received = verify_response(record, url, cutoff)
    if not body or record["http_status"] != 200 or record["error"] is not None:
        raise ValueError(f"HTTP source unavailable for {name}")
    return body, {
        "url": url,
        "received_at_utc": received.isoformat(),
        "body_sha256": record["body_sha256"],
        "last_modified_header": record["headers"].get("Last-Modified"),
    }


def source_path(path):
    if _check(path, collection=True) != path:
        raise ValueError("EIA archive path contains a symlink")
    return path


def long_date(value):
    return datetime.strptime(value, "%B %d, %Y").date()


def scheduled_releases(body, *, start=START, end=END):
    page = BeautifulSoup(body, "html.parser")
    if not re.search(r"10:30\s*a\.m\. eastern time on Wednesday", page.get_text(" ", strip=True)):
        raise ValueError("EIA standard release schedule changed")
    exceptions = {}
    for row in page.select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.select("th, td")]
        if len(cells) != 5 or not re.fullmatch(HEADING_DATE, cells[0]):
            continue
        week_end, release_day = map(long_date, cells[:2])
        release_time = datetime.strptime(cells[3].replace(".", "").upper(), "%I:%M %p").time()
        if week_end in exceptions or release_day.strftime("%A") != cells[2]:
            raise ValueError(f"Conflicting EIA release exception for {week_end}")
        exceptions[week_end] = datetime.combine(release_day, release_time, EASTERN)

    releases = {}
    week_end = start - timedelta(days=(start.weekday() - 4) % 7)
    while week_end <= end:
        standard = datetime.combine(week_end + timedelta(days=5), time(10, 30), EASTERN)
        scheduled = exceptions.get(week_end, standard)
        if start <= scheduled.date() <= end:
            if scheduled.date() in releases:
                raise ValueError(f"Multiple EIA editions scheduled on {scheduled.date()}")
            releases[scheduled.date()] = (week_end, scheduled)
        week_end += timedelta(days=7)
    return releases


def dated_issues(body):
    issues = {}
    for link in BeautifulSoup(body, "html.parser").select("a[href]"):
        url = urljoin(INDEX, link["href"])
        match = ISSUE.fullmatch(url.removeprefix(INDEX))
        if match is None or not url.startswith(INDEX):
            continue
        day = date.fromisoformat(match[2].replace("_", "-"))
        if day.year == int(match[1]) and START <= day <= END:
            issues[day] = url
    return issues


def inventory_values(body, week_end):
    header, *rows = csv.reader(StringIO(body.decode("utf-8-sig")))
    expected = (week_end, week_end - timedelta(days=7))
    dated_columns = tuple(datetime.strptime(field, "%m/%d/%y").date() for field in header[1:3])
    if dated_columns != expected or header[3:4] != ["Difference"]:
        raise ValueError("EIA inventory table has a different period or change column")
    (commercial,) = [row for row in rows if row and row[0] == LABEL]
    current, previous, change = map(Decimal, commercial[1:4])
    if (
        not all(value.is_finite() for value in (current, previous, change))
        or min(current, previous) <= 0
    ):
        raise ValueError("Invalid EIA commercial inventory figure")
    if abs(current - previous - change) > Decimal("0.001"):
        raise ValueError("Published change exceeds inventory rounding tolerance")
    return {
        "current_million_barrels": str(current),
        "prior_million_barrels": str(previous),
        "published_change_million_barrels": str(change),
        "differs_from_subtracting_displayed_levels": current - previous != change,
    }


def release_inventory(folder, scheduled, week_end, url, *, fetch):
    day = scheduled.date()
    body, page = read_source(folder, f"{day}-edition", url, fetch=fetch)
    soup = BeautifulSoup(body, "html.parser")
    heading = ISSUE_HEADING.search(" ".join(soup.get_text(" ", strip=True).split()))
    if heading is None or tuple(map(long_date, heading.groups())) != (week_end, day):
        raise ValueError("EIA edition heading disagrees with the expected week and release")
    if not soup.find("a", href="csv/table4.csv"):
        raise ValueError("EIA edition does not link its own inventory table")
    table, source = read_source(
        folder, f"{day}-table4", urljoin(url, "csv/table4.csv"), fetch=fetch
    )
    available = max(stamp(page["received_at_utc"]), stamp(source["received_at_utc"]))
    return {
        "status": "verified",
        **inventory_values(table, week_end),
        "local_archive_available_at_utc": available.isoformat(),
        "publisher_actual_publication_at_utc": None,
        "archived_copies_received_by_schedule": available <= scheduled,
        "sources": {"edition": page, "table4_csv": source},
    }


def audit(folder, *, fetch):
    timetable, schedule_source = read_source(folder, "schedule", SCHEDULE, fetch=fetch)
    catalog, index_source = read_source(folder, "archive-index", INDEX, fetch=fetch)
    expected = scheduled_releases(timetable)
    issues = dated_issues(catalog)
    editions = {}
    for day, (week_end, scheduled) in expected.items():
        try:
            if day not in issues:
                raise ValueError("Scheduled edition missing from the EIA archive index")
            details = release_inventory(folder, scheduled, week_end, issues[day], fetch=fetch)
        except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
            details = {"status": "unverified", "reason": str(error)}
        editions[day.isoformat()] = {
            "week_ending": week_end.isoformat(),
            "scheduled_release_et": scheduled.isoformat(),
            "scheduled_release_utc": scheduled.astimezone(UTC).isoformat(),
            **details,
        }
    unexpected = sorted(day.isoformat() for day in set(issues) - set(expected))
    return {
        "scope": "eia_inventory_source_feasibility_v1",
        "schedule": schedule_source,
        "archive_index": index_source,
        "expected_editions": len(expected),
        "verified_editions": sum(row["status"] == "verified" for row in editions.values()),
        "unexpected_archive_release_dates": unexpected,
        "editions": editions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--fetch", action="store_true", help="collect missing public sources")
    args = parser.parse_args()
    try:
        folder = source_path(args.archive.expanduser().absolute())
        report = audit(folder, fetch=args.fetch)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    if (
        report["unexpected_archive_release_dates"]
        or report["verified_editions"] != report["expected_editions"]
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
