"""Capture public issue changes around the December 4 entry quote cutoff."""

import argparse
import csv
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from io import StringIO
from itertools import pairwise
from math import isfinite
from pathlib import Path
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
EASTERN = ZoneInfo("America/New_York")
MARK = utc(datetime.combine(SESSION, time(10), EASTERN))
MICHIGAN = "https://www.sca.isr.umich.edu/"
NEW_YORK_FED = (
    "https://www.newyorkfed.org/medialibrary/research/interactives/data/gscpi/"
    "gscpi_interactive_data.csv"
)
HEADING = re.compile(r"(Preliminary|Final) Results for ([A-Za-z]+ [0-9]{4})")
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
    if len(matches) != 1:
        raise ValueError("Michigan homepage must identify one survey issue")
    stage, period = matches[0].groups()
    if "Index of Consumer Sentiment" not in page.get_text(" ", strip=True):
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
    vintages = [date(1899, 12, 30) + timedelta(days=int(value)) for value in header[1:]]
    if any(day.day != 1 for day in vintages) or any(
        first >= second for first, second in pairwise(vintages)
    ):
        raise ValueError("New York Fed vintage labels must be increasing month starts")

    last_reference = None
    last_row = []
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            raise ValueError("New York Fed export row and header widths disagree")
        reference = datetime.strptime(row[0], "%d-%b-%Y").date()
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
        "vintage_label": str(vintages[-1]),
    }


SOURCES = {
    "michigan_consumer_sentiment": (
        MICHIGAN,
        michigan_issue,
        {"reference_month": "2026-12-01", "stage": "preliminary"},
        {"reference_month": "2026-11-01", "stage": "final"},
    ),
    "new_york_fed_supply_chain_pressure": (
        NEW_YORK_FED,
        supply_chain_issue,
        {"reference_month": "2026-11-01", "vintage_label": "2026-12-01"},
        {"reference_month": "2026-10-01", "vintage_label": "2026-11-01"},
    ),
}


def capture(root, source):
    directory = safe_path(root / source)
    url, _, _, _ = SOURCES[source]
    receipt = request(url)
    requested = stamp(receipt["requested_at_utc"])
    path = safe_path(directory / f"{requested:{ATTEMPT_FORMAT}}.json")
    publish(path, receipt)
    return path


def replay(path, source, cutoff):
    raw = safe_path(path).read_bytes()
    receipt = json.loads(raw)
    url, identify, target, previous = SOURCES[source]
    body, received = verify_response(receipt, url, cutoff)
    if body is None:
        return None
    requested = stamp(receipt["requested_at_utc"])
    if (
        path.stem != f"{requested:{ATTEMPT_FORMAT}}"
        or requested.astimezone(EASTERN).date() != SESSION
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
    identity = identify(body)
    if identity == target:
        status = "target_observed" if received >= MARK else "target_before_schedule"
    elif identity == previous:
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
        "observations": observations,
        "invalid_attempts": invalid,
        "first_target_observation": min(
            target, key=lambda item: item["received_at_utc"], default=None
        ),
    }


def audit(root, cutoff):
    cutoff = utc(cutoff)
    return {
        "as_of_utc": cutoff.isoformat(),
        "session_date_et": SESSION.isoformat(),
        "scheduled_at_utc": MARK.isoformat(),
        "sources": {source: audit_source(root, source, cutoff) for source in SOURCES},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--source", choices=SOURCES)
    args = parser.parse_args()
    now = now_utc()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or (args.as_of and (args.mode == "capture" or args.as_of > now)):
            raise ValueError("Expected an archive root and an optional past cutoff for audit only")
        directory = safe_path(root / ARCHIVE / SESSION.isoformat())
        if args.mode == "capture":
            if now.astimezone(EASTERN).date() != SESSION:
                raise ValueError("Publication observation is scoped to the scheduled study date")
            sources = (args.source,) if args.source else SOURCES
            with ThreadPoolExecutor(max_workers=len(sources)) as pool:
                list(pool.map(lambda source: capture(directory, source), sources))
        elif args.source:
            raise ValueError("Source selection is only available during capture")
        report = audit(directory, args.as_of or now_utc())
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
