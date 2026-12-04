"""Capture public issue changes around the employment-study entry quote cutoffs."""

import argparse
import csv
import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from io import StringIO
from itertools import pairwise
from math import isfinite
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from audit_xlf_basket_sources import safe_path
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, request, stamp, verify_response

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-entry-publications-v1")
SESSION = date(2026, 12, 4)
COMPARISON = date(2026, 12, 11)
EASTERN = ZoneInfo("America/New_York")
MICHIGAN = "https://www.sca.isr.umich.edu/"
NEW_YORK_FED = (
    "https://www.newyorkfed.org/medialibrary/research/interactives/data/gscpi/"
    "gscpi_interactive_data.csv"
)
CENSUS = "https://www.census.gov/econ/bfs/current/index.html"
DSGE = "https://libertystreeteconomics.newyorkfed.org/dsge/"
HEADING = re.compile(r"(Preliminary|Final) Results for ([A-Za-z]+ [0-9]{4})")
MICHIGAN_WAITING_NOTICE = "Please refresh your browser at 10:00 AM Eastern"
CENSUS_DATE = re.compile(r"FOR IMMEDIATE RELEASE:\s*([A-Za-z]+, [A-Za-z]+ [0-9]{1,2}, [0-9]{4})")
CENSUS_MONTH = re.compile(r"\bBusiness Applications for ([A-Za-z]+ [0-9]{4}),")
DSGE_TITLE = re.compile(r"The New York Fed DSGE Model Forecast\s*[—–-]\s*([A-Za-z]+ [0-9]{4})")
ATTEMPT_FORMAT = "%Y%m%dT%H%M%S%fZ"
ATTEMPT = re.compile(r"[0-9]{8}T[0-9]{12}Z\.json")
UNREADABLE = (OSError, ValueError, TypeError, KeyError, OverflowError, csv.Error)


def michigan_issue(body):
    page = BeautifulSoup(body, "html.parser")
    matches = [
        match
        for heading in page.select("h1")
        if (match := HEADING.fullmatch(heading.get_text(" ", strip=True)))
    ]
    waiting = page.select("div#waiting")
    has_results_table = "Index of Consumer Sentiment" in page.get_text(" ", strip=True)
    if waiting:
        if (
            len(waiting) != 1
            or waiting[0].get_text(" ", strip=True) != MICHIGAN_WAITING_NOTICE
            or matches
            or has_results_table
        ):
            raise ValueError("Michigan homepage has an ambiguous release notice")
        return {"publication_notice": MICHIGAN_WAITING_NOTICE}
    if len(matches) != 1:
        raise ValueError("Michigan homepage must identify one survey issue")
    stage, period = matches[0].groups()
    if not has_results_table:
        raise ValueError("Michigan survey results table is absent")
    return {
        "reference_month": str(datetime.strptime(period, "%B %Y").date()),
        "stage": stage.lower(),
    }


def supply_chain_issue(body):
    rows = csv.reader(StringIO(body.decode("utf-8-sig")), strict=True)
    header = next(rows, [])
    if len(header) < 2 or header[0] != "Date":
        raise ValueError("Expected New York Fed dates and vintage columns")
    labels = header[1:]
    use_excel_dates = all(label.isdecimal() for label in labels)
    if use_excel_dates:
        vintages = [date(1899, 12, 30) + timedelta(days=int(label)) for label in labels]
    else:
        vintages = [datetime.strptime(label, "%m/%d/%Y").date() for label in labels]
    if any(day.day != 1 for day in vintages) or any(
        first >= second for first, second in pairwise(vintages)
    ):
        raise ValueError("New York Fed vintage labels must be increasing month starts")

    newest_vintage = vintages[-1]
    reference_format = "%d-%b-%Y" if use_excel_dates else "%d-%b-%y"
    last_reference = None
    last_row = []
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            raise ValueError("New York Fed export row and header widths disagree")
        reference = datetime.strptime(row[0], reference_format).date()
        if not use_excel_dates:
            # Use the century implied by the newest full-year column label.
            years_back = (newest_vintage.year - reference.year) % 100
            reference = reference.replace(year=newest_vintage.year - years_back)
        if (reference + timedelta(days=1)).day != 1 or (
            last_reference is not None and reference <= last_reference
        ):
            raise ValueError("New York Fed reference dates must be increasing month ends")
        last_reference = reference
        last_row = row
    if last_reference is None or not last_row[-1].strip() or not isfinite(float(last_row[-1])):
        raise ValueError("New York Fed export lacks a current vintage observation")
    return {
        "reference_month": str(last_reference.replace(day=1)),
        "vintage_label": str(newest_vintage),
    }


def census_issue(body):
    page = BeautifulSoup(body, "html.parser")
    dates = [
        match[1]
        for heading in page.select("h4")
        if (match := CENSUS_DATE.fullmatch(heading.get_text(" ", strip=True)))
    ]
    months = set(CENSUS_MONTH.findall(" ".join(page.get_text(" ", strip=True).split())))
    if len(dates) != 1 or len(months) != 1:
        raise ValueError("Census release must identify one issue date and reference month")
    (month,) = months
    return {
        "reference_month": str(datetime.strptime(month, "%B %Y").date()),
        "issue_date": str(datetime.strptime(dates[0], "%A, %B %d, %Y").date()),
    }


def dsge_issue(body):
    page = BeautifulSoup(body, "html.parser")
    for heading in page.select("h2.ts-blog-article-title"):
        match = DSGE_TITLE.fullmatch(" ".join(heading.get_text(" ", strip=True).split()))
        if match is None:
            continue
        month = datetime.strptime(match[1], "%B %Y").date()
        link = heading.select_one("a[href]")
        date_heading = heading.parent.find_previous_sibling()
        expected_path = f"/{month:%Y/%m}/the-new-york-fed-dsge-model-forecast-{month:%B-%Y}/"
        if (
            link is None
            or date_heading is None
            or "ts-blog-strap" not in date_heading.get("class", [])
        ):
            raise ValueError("New York Fed DSGE issue link or date is absent")
        url = urlsplit(link["href"])
        if (
            url.scheme != "https"
            or url.netloc != urlsplit(DSGE).netloc
            or url.path != expected_path.lower()
            or url.query
            or url.fragment
        ):
            raise ValueError("New York Fed DSGE issue link disagrees with its edition")
        issue = datetime.strptime(date_heading.get_text(" ", strip=True), "%B %d, %Y").date()
        if issue.replace(day=1) != month:
            raise ValueError("New York Fed DSGE issue date disagrees with its edition")
        return {"edition_month": str(month), "issue_date": str(issue)}
    raise ValueError("New York Fed DSGE archive does not identify a forecast")


@dataclass(frozen=True)
class Release:
    url: str
    identify: Callable[[bytes], dict[str, str]]
    target: dict[str, str]
    previous: dict[str, str]
    day: date
    hour_et: int

    @property
    def scheduled_at(self):
        return utc(datetime.combine(self.day, time(self.hour_et), EASTERN))


SOURCES = {
    "michigan_consumer_sentiment": Release(
        MICHIGAN,
        michigan_issue,
        {"reference_month": "2026-12-01", "stage": "preliminary"},
        {"reference_month": "2026-11-01", "stage": "final"},
        SESSION,
        10,
    ),
    "new_york_fed_supply_chain_pressure": Release(
        NEW_YORK_FED,
        supply_chain_issue,
        {"reference_month": "2026-11-01", "vintage_label": "2026-12-01"},
        {"reference_month": "2026-10-01", "vintage_label": "2026-11-01"},
        SESSION,
        10,
    ),
    "census_business_formation": Release(
        CENSUS,
        census_issue,
        {"reference_month": "2026-11-01", "issue_date": "2026-12-11"},
        {"reference_month": "2026-10-01", "issue_date": "2026-11-12"},
        COMPARISON,
        10,
    ),
    "new_york_fed_dsge": Release(
        DSGE,
        dsge_issue,
        {"edition_month": "2026-12-01", "issue_date": "2026-12-11"},
        {"edition_month": "2026-09-01", "issue_date": "2026-09-18"},
        COMPARISON,
        9,
    ),
}


def capture(root, source):
    directory = safe_path(root / source)
    receipt = request(SOURCES[source].url)
    requested = stamp(receipt["requested_at_utc"])
    path = safe_path(directory / f"{requested:{ATTEMPT_FORMAT}}.json")
    publish(path, receipt)
    return path


def replay(path, source, cutoff):
    raw = safe_path(path).read_bytes()
    receipt = json.loads(raw)
    release = SOURCES[source]
    body, received = verify_response(receipt, release.url, cutoff)
    if body is None:
        return None
    requested = stamp(receipt["requested_at_utc"])
    if (
        path.stem != f"{requested:{ATTEMPT_FORMAT}}"
        or requested.astimezone(EASTERN).date() > release.day
    ):
        raise ValueError("Release receipt path and observation session disagree")

    evidence = {
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "body_sha256": receipt["body_sha256"],
        "http_status": receipt["http_status"],
    }
    if receipt["http_status"] != 200 or receipt["error"] is not None:
        return {**evidence, "status": "request_failed", "error": receipt["error"]}
    identity = release.identify(body)
    if "publication_notice" in identity:
        status = "publication_pending_notice"
    elif identity == release.target:
        status = "target_observed" if received >= release.scheduled_at else "target_before_schedule"
    elif identity == release.previous:
        status = "previous_issue"
    else:
        status = "unexpected_issue"
    return {**evidence, **identity, "status": status}


def audit_source(root, source, cutoff):
    observations, invalid = [], []
    for path in sorted(safe_path(root / source).glob("*.json")):
        if not ATTEMPT.fullmatch(path.name):
            continue
        try:
            if datetime.strptime(path.stem, ATTEMPT_FORMAT).replace(tzinfo=UTC) > cutoff:
                continue
            evidence = replay(path, source, cutoff)
        except UNREADABLE as error:
            invalid.append({"attempt": path.name, "reason": str(error)})
        else:
            if evidence is not None:
                observations.append(evidence)
    target = (item for item in observations if item["status"] == "target_observed")
    return {
        "as_of_utc": cutoff.isoformat(),
        "scheduled_at_utc": SOURCES[source].scheduled_at.isoformat(),
        "observations": observations,
        "invalid_attempts": invalid,
        "first_target_observation": min(
            target, key=lambda item: item["received_at_utc"], default=None
        ),
    }


def source_names(session):
    return tuple(name for name, release in SOURCES.items() if release.day == session)


def audit(root, cutoff, session=SESSION):
    cutoff = utc(cutoff)
    return {
        "as_of_utc": cutoff.isoformat(),
        "session_date_et": session.isoformat(),
        "entry_cutoff_utc": utc(datetime.combine(session, time(10), EASTERN)).isoformat(),
        "sources": {source: audit_source(root, source, cutoff) for source in source_names(session)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument(
        "--session", type=date.fromisoformat, choices=(SESSION, COMPARISON), default=SESSION
    )
    parser.add_argument("--source", choices=SOURCES)
    args = parser.parse_args()
    now = now_utc()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or (args.as_of and (args.mode == "capture" or args.as_of > now)):
            raise ValueError("Expected an archive root and an optional past cutoff for audit only")
        directory = safe_path(root / ARCHIVE / args.session.isoformat())
        if args.mode == "capture":
            sources = source_names(args.session)
            if args.source and args.source not in sources:
                raise ValueError("Source does not belong to the selected study date")
            if now.astimezone(EASTERN).date() > args.session:
                raise ValueError("Capture must occur by the end of the selected study date")
            if args.source:
                sources = (args.source,)
            with ThreadPoolExecutor(max_workers=len(sources)) as pool:
                list(pool.map(lambda source: capture(directory, source), sources))
        elif args.source:
            raise ValueError("Source selection is only available during capture")
        report = audit(directory, args.as_of or now_utc(), args.session)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
