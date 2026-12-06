"""Retain calendar context for the 2026 Census business-formation releases."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import audit_bfs_vintages as bfs
import scheduled_publisher_receipts as receipts
from audit_nyfed_household_debt_context import attempt
from audit_ui_claims_calendar import EASTERN, child_cells, nyfed_calendar
from bs4 import BeautifulSoup
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/c28-release-context-v1")
BLS = "https://www.bls.gov/schedule/2026/"
LEGACY_BLS_MIRROR = "https://blsmon1.bls.gov/schedule/2026/home.htm"
NYFED_BLS_TITLES = {
    "Consumer Price Index": "Consumer Price Index",
    "Producer Price Index (PPI)": "Producer Price Index",
    "Real Earnings": "Real Earnings",
    "Employment Situation": "Employment Situation",
}
BEA = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
EIA = "https://ir.eia.gov/ngs/schedule.html"
MICHIGAN = "https://data.sca.isr.umich.edu/fetchdoc.php?docid=79628"
NYFED = "https://www.newyorkfed.org/research/calendars"
YEAR = 2026
MONTHS = {date(YEAR, month, 1).strftime("%B"): month for month in range(1, 13)}
UNREADABLE = (*bfs.UNREADABLE, PyPdfError)


def nyfed_name(day):
    return f"nyfed-{day:%Y-%m}"


def source_urls(cohort, *, bls_url=BLS):
    if bls_url not in (BLS, LEGACY_BLS_MIRROR):
        raise ValueError("Unrecognized BLS annual calendar URL")
    return {
        "bls": bls_url,
        "bea": BEA,
        "eia": EIA,
        "michigan": MICHIGAN,
        **{nyfed_name(day): f"{NYFED}/i-{day:%b%y}.html".lower() for day, _ in cohort.values()},
    }


def bls_calendar(body):
    page = BeautifulSoup(body, "html.parser")
    if (
        page.title is None
        or page.title.get_text(strip=True) != f"Schedule of Selected Releases {YEAR}"
        or "All times on calendar are Eastern Time" not in page.get_text(" ", strip=True)
    ):
        raise ValueError("BLS release calendar year or Eastern clock is absent")
    result = {}
    for row in page.select("tr:has(> td.desc-cell)"):
        label, clock, title = child_cells(row)
        day = datetime.strptime(label, "%A, %B %d, %Y").date()
        if day.year != YEAR or not title:
            raise ValueError("BLS calendar row has a different year or lacks a title")
        if clock:
            scheduled = datetime.strptime(clock, "%I:%M %p").time()
            result.setdefault(day, []).append((scheduled, title))
    if {day.month for day in result} != set(MONTHS.values()):
        raise ValueError("BLS release calendar lacks a month of clocked rows")
    return result


def bea_calendar(body):
    calendar = re.sub(r"\r?\n[ \t]", "", body.decode("utf-8-sig"))
    lines = calendar.splitlines()
    if not (
        lines[0] == "BEGIN:VCALENDAR"
        and lines[-1] == "END:VCALENDAR"
        and "PRODID://BEA-Release-Calendar-Subscription//" in lines
        and "X-WR-TIMEZONE:America/New_York" in lines
    ):
        raise ValueError("BEA release calendar identity or Eastern zone is absent")
    result = {}
    events = re.findall(r"^BEGIN:VEVENT\r?\n(.*?)^END:VEVENT\r?$", calendar, re.M | re.S)
    if len(events) != lines.count("BEGIN:VEVENT") or len(events) != lines.count("END:VEVENT"):
        raise ValueError("BEA release calendar has an incomplete event")
    for event in events:
        (value,) = re.findall(r"^DTSTART(?:;VALUE=DATE-TIME)?:(\d{8}T\d{6}Z)\r?$", event, re.M)
        (title,) = re.findall(r"^SUMMARY:([^\r\n]+)", event, re.M)
        scheduled = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        eastern = scheduled.astimezone(EASTERN)
        if eastern.year == YEAR:
            title = re.sub(r"\\([,;\\])", r"\1", title)
            result.setdefault(eastern.date(), []).append((eastern.time(), title))
    if {day.month for day in result} != set(MONTHS.values()):
        raise ValueError("BEA release calendar lacks a month of clocked rows")
    return result


def michigan_calendar(body):
    (page,) = PdfReader(BytesIO(body)).pages
    content = page.extract_text()
    if f"RELEASE DATES FOR {YEAR}:" not in content or "UNIVERSITY OF MICHIGAN" not in content:
        raise ValueError("Michigan survey release calendar identity or year is absent")
    expected = {(month, stage) for month in MONTHS for stage in ("Prelim", "Final")}
    result = {}
    for month, number, stage in re.findall(
        r"^([A-Z][a-z]+) +(\d{1,2}) +\1 +(Prelim|Final) *\r?$", content, re.M
    ):
        expected.remove((month, stage))
        day = date(YEAR, MONTHS[month], int(number))
        result.setdefault(day, []).append((None, f"{month} Surveys of Consumers ({stage})"))
    if expected or len(result) != 24:
        raise ValueError("Michigan release calendar lacks distinct preliminary and final dates")
    return result


def eia_calendar(body, days):
    page = BeautifulSoup(body, "html.parser")
    title = "Weekly Natural Gas Storage Report"
    regular = "at 10:30 a.m. eastern time on Thursdays with the following exceptions"
    if page.title is None or title not in page.title.get_text() or regular not in page.get_text():
        raise ValueError("EIA storage calendar identity or regular release clock is absent")
    alternate = {}
    for row in page.select("tr:has(> td)"):
        label, weekday, clock, _ = child_cells(row)
        day = datetime.strptime(label.partition(" - ")[0], "%B %d, %Y").date()
        if weekday != f"{day:%A}" or day in alternate:
            raise ValueError("EIA storage calendar has an inconsistent alternate date")
        alternate[day] = datetime.strptime(clock.replace(".", ""), "%I:%M %p").time()
    if not any(day.year == YEAR for day in alternate):
        raise ValueError("EIA storage calendar lacks the cohort year's holiday schedule")
    shifted_weeks = {day.isocalendar()[:2] for day in alternate}
    result = {day: [(clock, title)] for day, clock in alternate.items()}
    for day in days:
        if day.weekday() == 3 and day.isocalendar()[:2] not in shifted_weeks:
            result[day] = [(time(10, 30), title)]
    return result


def relation(scheduled, release):
    if scheduled is None:
        return "date_only"
    delay = scheduled - release
    if delay < timedelta(0):
        return "earlier_same_day"
    if not delay:
        return "at_census_clock"
    if delay < timedelta(hours=1):
        return "inside_first_hour_after"
    return "at_or_after_first_hour_end"


def event_rows(calendar, day, release):
    rows = []
    for clock, title in calendar.get(day, []):
        scheduled = (
            datetime.combine(day, clock, EASTERN).astimezone(UTC) if clock is not None else None
        )
        rows.append(
            {
                "title": title,
                "scheduled_at_utc": scheduled.isoformat() if scheduled is not None else None,
                "relation": relation(scheduled, release),
            }
        )
    return sorted(rows, key=lambda row: (row["scheduled_at_utc"] or "", row["title"]))


def new_york_fed_bls_disagreements(monthly, bls, day, release):
    disagreements = []
    official = bls.get(day, [])
    for clock, title in monthly.get(day, []):
        bls_name = NYFED_BLS_TITLES.get(title)
        if bls_name is not None and not any(
            other_clock == clock and other_title.startswith(f"{bls_name} for ")
            for other_clock, other_title in official
        ):
            disagreements.append((clock, title))
    return event_rows({day: disagreements}, day, release)


def census_cohort(report):
    if report["status"] != "verified":
        raise ValueError("Verify the original Census edition report before using its cohort")
    next_release = report["next_scheduled"]
    editions = {**report["editions"], next_release["reference_month"]: next_release}
    result = {}
    for label, edition in editions.items():
        day = date.fromisoformat(edition["release_date_et"])
        clock = stamp(edition["scheduled_at_utc"])
        if day != clock.astimezone(EASTERN).date() or day.year != YEAR:
            raise ValueError("The Census release date differs from its Eastern clock")
        result[label] = (day, clock)
    return result


def reconstruct(folder, census_folder, cutoff):
    census = bfs.verify(census_folder, cutoff)
    cohort = census_cohort(census)
    bls_receipt = json.loads(receipts.receipt_path(folder, "bls").read_bytes())
    urls = source_urls(cohort, bls_url=bls_receipt["url"])

    def parse(*bodies):
        pages = dict(zip(urls, bodies, strict=True))
        annual = {
            "bls": bls_calendar(pages["bls"]),
            "bea": bea_calendar(pages["bea"]),
            "eia": eia_calendar(pages["eia"], (day for day, _ in cohort.values())),
            "michigan": michigan_calendar(pages["michigan"]),
        }
        editions = {}
        for label, (day, release) in cohort.items():
            monthly = nyfed_calendar(pages[nyfed_name(day)], month=day.replace(day=1))
            editions[label] = {
                "release_date_et": day.isoformat(),
                "census_scheduled_at_utc": release.isoformat(),
                "events_by_calendar": {
                    source: event_rows(calendar, day, release)
                    for source, calendar in {**annual, "new_york_fed": monthly}.items()
                },
            }
            if urls["bls"] == BLS:
                editions[label]["new_york_fed_bls_schedule_disagreements"] = (
                    new_york_fed_bls_disagreements(monthly, annual["bls"], day, release)
                )
        return {
            "scope": "c28_calendar_schedule_context",
            "census_report_sha256": census["report_sha256"],
            "census_report_available_at_utc": census["available_at_utc"],
            "next_scheduled_reference_month": census["next_scheduled"]["reference_month"],
            "source_urls": urls,
            "editions": editions,
        }

    report = receipts.reconstruct(folder, urls, parse, UNREADABLE)
    if stamp(report["started_at_utc"]) < stamp(census["available_at_utc"]):
        raise ValueError("Calendar capture predates the source cohort's local availability")
    return report


def verify(folder, census_folder, cutoff):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed"}
    raw, available = publication
    report = json.loads(raw)
    if (
        report != reconstruct(folder, census_folder, available)
        or stamp(report["last_source_received_at_utc"]) > available
    ):
        raise ValueError("C28 calendar report differs from its receipts or publication clock")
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
    parser.add_argument("--census-archive", required=True)
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or args.as_of > clock):
        parser.error("Only verify accepts a past cutoff")
    try:
        root = _check(args.root, collection=True)
        census_folder = attempt(checked(root / bfs.ARCHIVE), args.census_archive)
        context_root = checked(root / ARCHIVE)
        if args.mode == "collect":
            urls = source_urls(census_cohort(bfs.verify(census_folder, clock)))
            collected = receipts.preflight(
                context_root,
                clock,
                lambda folder, started: receipts.capture(folder, urls, started, request),
                lambda folder: reconstruct(folder, census_folder, now_utc()),
            )
            report = verify(attempt(context_root, collected["archive"]), census_folder, now_utc())
        else:
            report = verify(attempt(context_root, args.archive), census_folder, args.as_of or clock)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
