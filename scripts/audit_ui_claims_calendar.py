"""Archive the calendar evidence for the December 2026 claims pilot."""

import argparse
import json
import re
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import scheduled_publisher_receipts as receipts
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/ui-claims-calendar-v1")
SOURCES = {
    "fred": "https://fred.stlouisfed.org/releases/calendar?rid=180&ve=2026-12-31&view=year&vs=2026-10-01",
    "new_york_fed": "https://www.newyorkfed.org/research/calendars/i-dec26.html",
    "bls": "https://blsmon1.bls.gov/schedule/2026/12_sched_list.htm",
    "census": "https://www.census.gov/economic-indicators/calendar-listview-2026.html",
}
EASTERN = ZoneInfo("America/New_York")
CENTRAL = ZoneInfo("America/Chicago")
START, END = date(2026, 12, 10), date(2026, 12, 31)
RELEASE_TIME, OPENING_CUTOFF = time(8, 30), time(10)
UNREADABLE = (OSError, KeyError, TypeError, ValueError)


def child_cells(row):
    return [node.get_text(" ", strip=True) for node in row.find_all("td", recursive=False)]


def fred_claims(body):
    soup = BeautifulSoup(body, "html.parser")
    if "All times are US Central Time" not in soup.get_text(" ", strip=True):
        raise ValueError("FRED claims calendar clock is absent")
    releases = {}
    for link in soup.select('tr a[href="/release?rid=180"]'):
        if link.get_text(" ", strip=True) != "Unemployment Insurance Weekly Claims Report":
            continue
        row = link.find_parent("tr")
        label = row.find_previous_sibling("tr").get_text(" ", strip=True).removesuffix(" Updated")
        day = datetime.strptime(label, "%A %B %d, %Y").date()
        if START <= day <= END:
            clock = datetime.strptime(child_cells(row)[0], "%I:%M %p").time()
            if day in releases:
                raise ValueError("Duplicate FRED claims date")
            releases[day] = datetime.combine(day, clock, CENTRAL).astimezone(EASTERN).time()
    if not releases:
        raise ValueError("FRED claims release dates are absent")
    return releases


def nyfed_calendar(body, *, month=date(2026, 12, 1)):
    soup = BeautifulSoup(body, "html.parser")
    visible = soup.get_text(" ", strip=True)
    if "all Eastern Time" not in visible or f"{month:%B %Y}" not in visible:
        raise ValueError("New York Fed calendar month or clock is absent")
    result = {}
    for node in soup.select("td span.ts-accordion-content"):
        cell_text = node.parent.get_text(" ", strip=True)
        match = re.match(r"(\d{1,2})\s", cell_text)
        if match is None:
            continue
        day = month.replace(day=int(match[1]))
        if day in result:
            raise ValueError("Duplicate day in the New York Fed calendar")
        entries = []
        pending = []
        for part in node.stripped_strings:
            clock = re.fullmatch(r"\((\d{2}:\d{2})\)", part)
            if clock is None:
                pending.append(part)
            else:
                if not pending:
                    raise ValueError("New York Fed calendar time lacks a release name")
                entries.append((time.fromisoformat(clock[1]), " ".join(pending)))
                pending.clear()
        if pending:
            raise ValueError("New York Fed release lacks a scheduled time")
        result[day] = entries
    if not result:
        raise ValueError("New York Fed release dates are absent")
    return result


def agency_calendar(body, publisher):
    soup = BeautifulSoup(body, "html.parser")
    result = {}
    rows = (
        soup.select("tr:has(td.desc-cell)")
        if publisher == "bls"
        else soup.select("table.sortable tr")
    )
    for row in rows:
        cells = child_cells(row)
        if publisher == "bls" and len(cells) >= 3:
            label, clock, release = cells[:3]
            template = "%A, %B %d, %Y"
        elif publisher == "census" and len(cells) >= 3:
            release, label, clock = cells[:3]
            template = "%B %d, %Y"
        else:
            continue
        if "December" in label and "2026" in label:
            parsed = datetime.strptime(label, template).date()
            if clock and clock != "–":
                result.setdefault(parsed, []).append(
                    (datetime.strptime(clock, "%I:%M %p").time(), release)
                )
    if not result:
        raise ValueError(f"December release dates are absent in the {publisher} calendar")
    return result


def classify(fred, calendars):
    nyfed = calendars["new_york_fed"]
    published_claims = {
        day: clock
        for day, items in nyfed.items()
        for clock, title in items
        if START <= day <= END and title == "Initial Claims"
    }
    if fred != published_claims or any(clock != RELEASE_TIME for clock in fred.values()):
        raise ValueError("FRED and New York Fed claims releases disagree with the review clock")
    sessions = schedule(str(START), str(END))
    rows = {}
    for day in sorted(fred):
        session = sessions.loc[str(day)]
        close = session.close.astimezone(EASTERN)
        overlaps = {
            name: [
                {"time_et": clock.isoformat(timespec="minutes"), "release": title}
                for clock, title in calendar.get(day, [])
                if RELEASE_TIME <= clock <= OPENING_CUTOFF and title != "Initial Claims"
            ]
            for name, calendar in calendars.items()
        }
        rows[str(day)] = {
            "claims_at_et": RELEASE_TIME.isoformat(timespec="minutes"),
            "session_close_et": close.isoformat(),
            "shortened_session": close.time() < time(16),
            "year_end_session": day == END,
            "other_releases_through_opening": overlaps,
        }
    return rows


def reconstruct(folder):
    def analyze(fred, nyfed, bls, census):
        return {
            "scope": "claims_calendar_context_only",
            "opening_cutoff_et_inclusive": OPENING_CUTOFF.isoformat(timespec="minutes"),
            "sessions": classify(
                fred_claims(fred),
                {
                    "new_york_fed": nyfed_calendar(nyfed),
                    "bls": agency_calendar(bls, "bls"),
                    "census": agency_calendar(census, "census"),
                },
            ),
        }

    return receipts.reconstruct(folder, SOURCES, analyze, UNREADABLE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("collect", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--archive")
    args = parser.parse_args()
    try:
        root = checked(_check(args.root, collection=True) / ARCHIVE)
        clock = now_utc()
        if args.mode == "collect":
            report = receipts.preflight(
                root,
                clock,
                lambda folder, started: receipts.capture(folder, SOURCES, started, request),
                reconstruct,
            )
        else:
            if args.archive is None or re.fullmatch(r"tmp[a-z0-9_]+", args.archive) is None:
                raise ValueError("Provide a retained calendar receipt directory")
            folder = checked(root / "preflight" / args.archive)
            evidence = read_timed_report(folder / "observation.json", clock)
            if evidence is None:
                raise ValueError("Calendar archive has no verified publication")
            raw, available = evidence
            report = json.loads(raw)
            if (
                report != reconstruct(folder)
                or stamp(report["last_source_received_at_utc"]) > available
            ):
                raise ValueError(
                    "Calendar observation disagrees with the original receipt bytes or clock"
                )
            report.update(archive=args.archive, available_at_utc=available.isoformat())
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
