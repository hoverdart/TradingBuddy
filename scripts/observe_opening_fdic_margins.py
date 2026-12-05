"""Collect and replay local receipts for the next FDIC quarterly banking profile."""

import argparse
import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from fdic_margin_source import (
    ARCHIVE,
    FDIC,
    PROFILE,
    linked_paths,
    overview_matches,
    reconcile,
    verify_edition,
)
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

EDITION = (2026, 4)
CONTROL = (2026, 3)
START = date(2027, 2, 1)
END = date(2027, 4, 7)
EASTERN = ZoneInfo("America/New_York")
SCOPE = "fdic_margin_release_observation_v1"
SOURCES = {"press": "press-releases", "briefing": "speeches"}
MARKER_SUFFIX = ".publication.json"


def identifier(edition):
    year, quarter = edition
    return f"{year}-Q{quarter}"


def overview_url(edition):
    year, quarter = edition
    return f"{PROFILE}-q{quarter}-{year}"


def active(now):
    return START <= now.astimezone(EASTERN).date() <= END


def document(record, url, available_at, started_at):
    body, received = verify_response(record, url, available_at)
    if body is None or stamp(record["requested_at_utc"]) < started_at:
        raise ValueError("FDIC response clock disagrees with its attempt or publication")
    meta = {
        "url": url,
        "http_status": record["http_status"],
        "error": record["error"],
        "http_received_at_utc": received.isoformat(),
        "body_sha256": record["body_sha256"],
    }
    if record["http_status"] != 200 or record["error"] is not None:
        return None, {**meta, "status": "http_unavailable"}
    main = BeautifulSoup(body, "html.parser").select_one("main")
    return main, {**meta, "status": "observed" if main is not None else "missing_main"}


def targets(main):
    options = {role: linked_paths(main, section) for role, section in SOURCES.items()}
    urls = {role: FDIC + next(iter(paths)) for role, paths in options.items() if len(paths) == 1}
    issues = {
        role: "missing_link" if not paths else "ambiguous_link"
        for role, paths in options.items()
        if len(paths) != 1
    }
    return urls, issues


def capture(folder, edition, *, preflight=False):
    started = now_utc()
    if not preflight and not active(started):
        return None
    url = overview_url(edition)
    record = request(url)
    main, _ = document(record, url, now_utc(), started)
    urls = targets(main)[0] if main is not None and overview_matches(main, *edition) else {}
    responses = {"overview": record, **{role: request(target) for role, target in urls.items()}}
    attempt = folder / f"{started:%Y%m%dT%H%M%S%fZ}-{uuid4().hex[:12]}.json"
    publish_timed_report(
        attempt,
        {
            "scope": SCOPE,
            "edition": identifier(edition),
            "mode": "preflight" if preflight else "scheduled",
            "started_at_utc": started.isoformat(),
            "responses": responses,
        },
    )
    return attempt


def inspect(raw, available, edition, *, preflight):
    attempt = json.loads(raw)
    started = stamp(attempt["started_at_utc"])
    if (
        attempt["scope"] != SCOPE
        or attempt["edition"] != identifier(edition)
        or attempt["mode"] != ("preflight" if preflight else "scheduled")
        or started > available
        or (not preflight and not active(started))
    ):
        raise ValueError("FDIC attempt disagrees with its edition, capture window or clock")
    responses = attempt["responses"]
    overview, meta = document(responses["overview"], overview_url(edition), available, started)
    verified_overview = overview is not None and overview_matches(overview, *edition)
    urls, issues = targets(overview) if verified_overview else ({}, {})
    if set(responses) != {"overview", *urls}:
        raise ValueError("FDIC dated receipt set disagrees with the captured overview links")
    if overview is not None and not verified_overview:
        meta["status"] = "wrong_edition"
    documents = {"overview": (overview, meta)}
    for role, target in urls.items():
        documents[role] = document(
            responses[role], target, available, stamp(meta["http_received_at_utc"])
        )
    return documents, urls, issues


def _next_opening(day):
    start = date.fromisoformat(day) + timedelta(days=1)
    calendar = schedule(start.isoformat(), (start + timedelta(days=7)).isoformat())
    return calendar.index[0].date().isoformat(), calendar.iloc[0]["open"].to_pydatetime()


def recover(folder, edition, now):
    for path in sorted(checked(folder).glob("*.json")):
        if path.name.endswith(MARKER_SUFFIX) or path.with_suffix(MARKER_SUFFIX).exists():
            continue
        raw = checked(path).read_bytes()
        inspect(raw, now, edition, preflight=False)
        publish_timed_report(path, json.loads(raw))


def replay(folder, edition, as_of, *, preflight=False):
    receipts = []
    for marker in sorted(checked(folder).glob(f"*{MARKER_SUFFIX}")):
        path = folder / (marker.name.removesuffix(MARKER_SUFFIX) + ".json")
        publication = read_timed_report(path, as_of)
        if publication is not None:
            raw, available = publication
            receipts.append((available, path.name, raw))
    attempts, timeline = [], []
    known = {}
    for available, name, raw in sorted(receipts):
        documents, urls, issues = inspect(raw, available, edition, preflight=preflight)
        ref = {
            "archive": name,
            "archive_sha256": sha256(raw).hexdigest(),
            "available_at_utc": available.isoformat(),
        }
        attempts.append(
            {
                **ref,
                "sources": {role: meta for role, (_, meta) in documents.items()},
                "link_issues": issues,
            }
        )
        overview, overview_meta = documents["overview"]
        if overview_meta["status"] == "observed":
            for role in SOURCES:
                if role in known and known[role][1]["url"] != urls.get(role):
                    del known[role]
            for role, (main, meta) in documents.items():
                if meta["status"] != "http_unavailable":
                    known[role] = (main, meta, ref)
        elif overview_meta["status"] != "http_unavailable":
            known.clear()

        row = {"available_at_utc": available.isoformat(), "status": "incomplete"}
        if all(role in known and known[role][0] is not None for role in ("overview", *SOURCES)):
            briefing = known["briefing"][0]
            try:
                verify_edition(known["overview"][0], briefing, *edition)
                facts = reconcile(known["overview"][0], known["press"][0], briefing)
            except ValueError as error:
                row.update(status="sources_disagree", reason=str(error))
            else:
                row.update(
                    status="reconciled",
                    facts=facts,
                    sources={role: {**meta, **proof} for role, (_, meta, proof) in known.items()},
                )
        timeline.append((available, row))

    reconciled = [
        (available, row["facts"]["publisher_release_date"])
        for available, row in timeline
        if row["status"] == "reconciled"
    ]
    result = {
        "scope": SCOPE,
        "edition": identifier(edition),
        "mode": "preflight" if preflight else "scheduled",
        "as_of_utc": as_of.isoformat(),
        "attempts": attempts,
        "latest": timeline[-1][1] if timeline else None,
        "opening_status": "awaiting_verified_release_date",
    }
    if reconciled:
        initial_date = reconciled[0][1]
        session, opens_at = _next_opening(initial_date)
        row = next((row for available, row in reversed(timeline) if available <= opens_at), None)
        conflict = any(
            available <= opens_at and day != initial_date for available, day in reconciled
        )
        by_open = row is not None and row["status"] == "reconciled" and not conflict
        status = "opening_pending"
        if as_of >= opens_at:
            status = "verified" if by_open else "unverified"
        result.update(
            first_observed_publisher_date=initial_date,
            first_open_session_et=session,
            first_open_utc=opens_at.isoformat(),
            publisher_date_disagrees=any(day != initial_date for _, day in reconciled),
            opening_status=status,
            candidate_at_open=row if as_of >= opens_at and by_open else None,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "status", "preflight"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp, help="historical cutoff for read-only status")
    args = parser.parse_args()
    if args.as_of is not None and args.mode != "status":
        parser.error("--as-of only applies to status")
    try:
        folder = checked(_check(args.root, collection=True) / ARCHIVE / "prospective")
        target = checked(folder / identifier(EDITION))
        if args.mode == "run-due":
            now = now_utc()
            if not active(now):
                return
            recover(target, EDITION, now)
            capture(target, EDITION)
        if args.mode == "preflight":
            report = {}
            for edition in (CONTROL, EDITION):
                check = checked(folder / "preflight" / identifier(edition))
                capture(check, edition, preflight=True)
                report[identifier(edition)] = replay(check, edition, now_utc(), preflight=True)
        else:
            report = replay(target, EDITION, args.as_of or now_utc())
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
