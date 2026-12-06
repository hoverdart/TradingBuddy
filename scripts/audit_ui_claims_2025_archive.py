"""Archive the DOL's 2025 claims editions and verify consecutive vintage coverage."""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp
from time import sleep

import audit_ui_claims_vintages as claims
import scheduled_publisher_receipts as receipts
from bs4 import BeautifulSoup
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response
from pypdf.errors import PyPdfError

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

YEAR = 2025
INDEX = "https://oui.doleta.gov/unemploy/archive.asp"
ARCHIVE = Path("data/quarantine/ui-claims-2025-vintages-v1")
SERIES = ("initial_claims", "continuing_claims")
UNREADABLE = (*claims.UNREADABLE, PyPdfError)


def edition_dates(body):
    days = set()
    for link in BeautifulSoup(body, "html.parser").find_all("a", href=True):
        match = re.fullmatch(rf"/press/{YEAR}/(\d{{6}})\.pdf", link["href"])
        if match is None:
            continue
        day = datetime.strptime(match[1], "%m%d%y").date()
        if day.year != YEAR or day in days or link.get_text(strip=True) != str(day.day):
            raise ValueError("DOL index contains an inconsistent or duplicate edition")
        days.add(day)
    if not days:
        raise ValueError("DOL index contains no dated reports for 2025")
    return sorted(days)


def unlisted_thursdays(days):
    listed = {day.isocalendar()[:2] for day in days}
    first = date(YEAR, 1, 1)
    offsets = range((3 - first.weekday()) % 7, (date(YEAR + 1, 1, 1) - first).days, 7)
    thursdays = (first + timedelta(days=offset) for offset in offsets)
    return [day.isoformat() for day in thursdays if day.isocalendar()[:2] not in listed]


def read_source(folder, name, url, earliest):
    raw = receipts.receipt_path(folder, name).read_bytes()
    receipt = json.loads(raw)
    received = stamp(receipt["received_at_utc"])
    if stamp(receipt["requested_at_utc"]) < earliest:
        raise ValueError("DOL request clock precedes the previous capture")
    body, _ = verify_response(receipt, url, received)
    status = receipt["http_status"]
    source = {
        "status": "received",
        "received_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
    }
    if not body or status != 200 or receipt["error"] is not None:
        source.update(status="source_unavailable", reason=receipt["error"] or f"HTTP {status}")
        body = None
    return source, body, received


def pair_status(previous, current):
    if previous is None or current is None:
        return {"status": "unverified_edition"}
    gaps = [
        kind
        for kind in SERIES
        if date.fromisoformat(current[kind]["week_ending"])
        - date.fromisoformat(previous[kind]["week_ending"])
        != claims.WEEK
    ]
    if gaps:
        return {"status": "reference_week_gap", "series": gaps}
    try:
        claims.reconcile_editions([previous, current])
    except ValueError:
        mismatches = [
            kind
            for kind in SERIES
            if previous[kind]["advance"] != current[kind]["previous_advance"]
        ]
        return {"status": "prior_advance_unmatched", "series": mismatches}
    return {"status": "verified_pair"}


def archive_contents(folder):
    started = stamp(json.loads(checked(folder / "started.json").read_bytes())["started_at_utc"])
    index, body, clock = read_source(folder, "publisher-index", INDEX, started)
    if body is None:
        raise ValueError("The DOL publisher index was unavailable")
    days = edition_dates(body)
    editions, facts, pairs, previous = {}, {}, {}, None
    for position, day in enumerate(days):
        label = day.isoformat()
        edition = None
        source, body, clock = read_source(folder, label, claims.dated_pdf(day), clock)
        if body is not None:
            try:
                edition = claims.parse_edition(body, day)
            except UNREADABLE as error:
                source.update(status="unverified_edition", reason=str(error))
            else:
                source["status"] = "verified_edition"
                facts[label] = edition
        editions[label] = source
        if position:
            pairs[label] = {
                "previous_release_date_et": days[position - 1].isoformat(),
                **pair_status(previous, edition),
            }
        previous = edition
    report = {
        "scope": "dol_claims_2025_historical_edition_coverage",
        "first_seen_basis": "local_archive_http_receipt",
        "publisher_index": index,
        "listed_editions": len(editions),
        "edition_statuses": dict(Counter(row["status"] for row in editions.values())),
        "pair_statuses": dict(Counter(row["status"] for row in pairs.values())),
        "unlisted_thursdays": unlisted_thursdays(days),
        "non_thursday_editions": [day.isoformat() for day in days if day.weekday() != 3],
        "last_source_received_at_utc": clock.isoformat(),
        "editions": editions,
        "pairs": pairs,
    }
    return report, facts


def reconstruct(folder):
    report, _ = archive_contents(folder)
    return report


def collect(archive):
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(mkdtemp(dir=archive))
    started = now_utc()
    receipts.capture(folder, {"publisher-index": INDEX}, started, request)
    _, body, _ = read_source(folder, "publisher-index", INDEX, started)
    if body is None:
        raise ValueError("The DOL publisher index was unavailable")
    for day in edition_dates(body):
        sleep(0.2)
        receipt = request(claims.dated_pdf(day), headers={"Cache-Control": "no-cache"})
        publish(receipts.receipt_path(folder, day.isoformat()), receipt)
    path = checked(folder / "observation.json")
    publish_timed_report(path, reconstruct(folder))
    return verify(folder, now_utc())


def verify(folder, cutoff, *, include_facts=False):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed"}
    raw, available = publication
    report = json.loads(raw)
    rebuilt, facts = archive_contents(folder)
    if report != rebuilt or stamp(report["last_source_received_at_utc"]) > available:
        raise ValueError("DOL archive report disagrees with its receipts or publication clock")
    return {
        **report,
        "status": "verified_archive",
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
        **({"edition_facts": facts} if include_facts else {}),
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
        archive = checked(_check(args.root, collection=True) / ARCHIVE)
        if args.mode == "collect":
            report = collect(archive)
        else:
            if args.archive is None or re.fullmatch(r"tmp[a-z0-9_]+", args.archive) is None:
                raise ValueError("Provide a retained archive directory name")
            report = verify(checked(archive / args.archive), args.as_of or clock)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report["status"] != "verified_archive")


if __name__ == "__main__":
    raise SystemExit(main())
