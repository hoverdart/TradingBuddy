"""Discover the next C27 advisory and retain scheduled New York Fed press receipts."""

import argparse
import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import audit_nyfed_household_debt_vintages as household
import scheduled_publisher_receipts as receipts
from audit_nyfed_household_debt_context import attempt
from bs4 import BeautifulSoup
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/c27-quarterly-household-credit-observer-v1")
INDEX = f"{household.PUBLISHER}/mediaadvisory/index.html"
INDEX_SOURCE = "advisory-index"
ADVISORY_SOURCE = "dated-advisory"
REFERENCE_YEAR = 2026
QUARTER = 4
REFERENCE_QUARTER = f"{REFERENCE_YEAR}Q{QUARTER}"
KNOWN_ADVISORY = household.EDITIONS[-1].sources[f"{household.EDITIONS[-1].label}-advisory"]


def advisory_link(index):
    page = BeautifulSoup(index, "html.parser")
    links = page.select("td.dirColR a.paraHeader[href]")
    if not any(urljoin(INDEX, link["href"]) == KNOWN_ADVISORY for link in links):
        raise ValueError("NY Fed advisory index is missing the last verified edition")
    prefix = f"New York Fed to Release Q{QUARTER} {REFERENCE_YEAR} Household Debt and Credit Report"
    candidates = {
        urljoin(INDEX, link["href"])
        for link in links
        if household.normalized(link).startswith(f"{prefix} ")
    }
    if len(candidates) > 1:
        raise ValueError("NY Fed advisory index has multiple links for the same quarter")
    if not candidates:
        return None
    (url,) = candidates
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.netloc != "www.newyorkfed.org"
        or parts.query
        or parts.fragment
        or not re.fullmatch(r"/newsevents/mediaadvisory/20\d{2}/\d{4}-20\d{2}[a-z]*", parts.path)
    ):
        raise ValueError("Household-credit advisory link is outside the dated NY Fed source")
    return url


def parse_advisory(body, *, year=REFERENCE_YEAR):
    label = f"Q{QUARTER} {year} Household Debt and Credit Report"
    page = BeautifulSoup(body, "html.parser")
    title = re.compile(
        rf"New York Fed to Release {re.escape(label)} on ([A-Za-z]+ \d{{1,2}}, \d{{4}})"
    )
    dates = [
        match[1]
        for heading in page.find_all("h1")
        if (match := title.fullmatch(household.normalized(heading))) is not None
    ]
    if len(dates) != 1:
        raise ValueError("NY Fed advisory title does not give a unique full release date")
    day = datetime.strptime(dates[0], "%B %d, %Y").date()
    if day.year <= year:
        raise ValueError("Fourth-quarter release date precedes the end of the reference quarter")
    announcement = f"will release its {label} on {day:%A}, {day:%B} {day.day}"
    clock = re.compile(
        rf"{re.escape(announcement)}(?:, {day.year})? at "
        r"(\d{1,2}:\d{2}) (AM|PM|a\.m\.|p\.m\.) ET\b"
    )
    times = {
        (match[1], match[2].replace(".", "").upper())
        for paragraph in page.find_all("p")
        for match in clock.finditer(household.normalized(paragraph))
    }
    if len(times) != 1:
        raise ValueError("NY Fed advisory body does not corroborate a unique public release clock")
    (local,) = times
    time = datetime.strptime(" ".join(local), "%I:%M %p").time()
    return day, datetime.combine(day, time, household.EASTERN).astimezone(UTC)


def archive_link(folder):
    record = json.loads(receipts.receipt_path(folder, INDEX_SOURCE).read_bytes())
    if record["http_status"] != 200 or record["error"] is not None:
        return None
    body, _ = verify_response(record, INDEX, stamp(record["received_at_utc"]))
    return advisory_link(body)


def capture_advisory(folder, started):
    receipts.capture(folder, {INDEX_SOURCE: INDEX}, started, request)
    try:
        link = archive_link(folder)
    except ValueError:
        return  # Retain the index so verification reports an unrecognized index or link.
    if link is not None:
        receipts.capture(folder, {ADVISORY_SOURCE: link}, started, request)


def reconstruct_advisory(folder):
    sources = {INDEX_SOURCE: INDEX}
    try:
        link = archive_link(folder)
    except ValueError:
        link = None  # The parser below revalidates the index and reports this as unverified.
    if link is not None:
        sources[ADVISORY_SOURCE] = link

    def parse(index, *advisories):
        link = advisory_link(index)
        if link is None:
            return {
                "announcement_status": "awaiting_advisory",
                "reference_quarter": REFERENCE_QUARTER,
            }
        (body,) = advisories
        day, release = parse_advisory(body)
        return {
            "announcement_status": "announced",
            "reference_quarter": REFERENCE_QUARTER,
            "release_date_et": day.isoformat(),
            "scheduled_at_utc": release.isoformat(),
            "advisory_url": link,
        }

    return receipts.reconstruct(folder, sources, parse, household.UNREADABLE)


def read_advisory(folder, cutoff):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed"}
    raw, available = publication
    report = json.loads(raw)
    if (
        report != reconstruct_advisory(folder)
        or stamp(report["last_source_received_at_utc"]) > available
    ):
        raise ValueError("NY Fed advisory report disagrees with the original receipts")
    return {
        **report,
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
    }


def discover(archive, clock):
    report = receipts.preflight(archive, clock, capture_advisory, reconstruct_advisory)
    return read_advisory(attempt(archive, report["archive"]), now_utc())


def observe(archive, advisory, cutoff, *, collect=False):
    if advisory.get("announcement_status") != "announced":
        return {
            "advisory": advisory,
            "capture_status": "awaiting_verified_schedule",
            "attempts": {},
        }
    release = stamp(advisory["scheduled_at_utc"])
    if stamp(advisory["available_at_utc"]) >= release:
        return {"advisory": advisory, "capture_status": "late_schedule", "attempts": {}}
    day = release.astimezone(household.EASTERN).date()
    edition = household.Edition(QUARTER, REFERENCE_YEAR, day, "")
    sources = {"dated-press-release": edition.sources[f"{edition.label}-release"]}
    slots = {"scheduled-release": release, **receipts.release_slots(release)}
    folder = checked(archive / "scheduled" / str(day) / f"{release:%H%M}Z")
    binding = {
        "release_date_et": day.isoformat(),
        "scheduled_at_utc": release.isoformat(),
        "sources": sources,
        "slots": receipts.slot_plan(slots),
    }

    def capture(slot, started):
        publish(
            checked(slot / "schedule.json"),
            {
                "binding": binding,
                "advisory_archive": advisory["archive"],
                "advisory_report_sha256": advisory["report_sha256"],
            },
        )
        receipts.capture(slot, sources, started, request)

    def reconstruct(slot, start=None):
        archived = json.loads(checked(slot / "schedule.json").read_bytes())
        source = read_advisory(attempt(archive, archived["advisory_archive"]), release)
        if (
            archived["binding"] != binding
            or source.get("report_sha256") != archived["advisory_report_sha256"]
            or source.get("scheduled_at_utc") != release.isoformat()
            or stamp(source["available_at_utc"]) >= release
        ):
            raise ValueError("Scheduled release receipt has a different or late advisory binding")
        report = receipts.reconstruct(
            slot,
            sources,
            lambda body: {
                "reference_quarter": REFERENCE_QUARTER,
                "rates_annualized_balance_share": household.parse_release(body, edition),
            },
            household.UNREADABLE,
            start,
        )
        return {**report, "advisory_report_sha256": archived["advisory_report_sha256"]}

    status = "scheduled"
    if collect:
        status = (
            "capture_slot"
            if receipts.run_due(folder, now_utc(), slots, capture, reconstruct)
            else "outside_capture_window"
        )
        cutoff = now_utc()
    return {
        **binding,
        "advisory": advisory,
        "capture_status": status,
        "attempts": receipts.replay(folder, cutoff, slots, reconstruct),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("discover", "status", "run-due"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past cutoff")
    if args.mode == "discover" and args.archive is not None:
        parser.error("Discovery creates a fresh advisory archive")
    try:
        root = checked(_check(args.root, collection=True) / ARCHIVE)
        cutoff = args.as_of or clock
        if args.mode == "discover":
            advisory = discover(root, clock)
            cutoff = now_utc()
        else:
            advisory = read_advisory(attempt(root, args.archive), cutoff)
        report = observe(root, advisory, cutoff, collect=args.mode == "run-due")
    except household.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
