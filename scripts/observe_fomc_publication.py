"""Archive local receipts of a dated FOMC statement or broadcast page."""

import argparse
import json
import re
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import sleep

import audit_fomc_quote_calendar as fed
import observe_fomc_quote_window as quotes
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, request, stamp, verify_response
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/fomc-publication-receipts-v1")
FILE_STAMP = "%Y%m%dT%H%M%S%fZ"
RECEIPT_FILE = re.compile(r"[0-9]{8}T[0-9]{12}Z\.json")
RELEASE_CLOCK = re.compile(r"For release at (\d{1,2}:\d{2}) (a\.m\.|p\.m\.) (EST|EDT)")
POLL_INTERVAL = timedelta(seconds=10)
BEFORE = timedelta(minutes=1)
AFTER = timedelta(minutes=2)


def endpoint(session, checkpoint):
    if checkpoint == "statement":
        return f"{fed.FED_URL}/newsevents/pressreleases/monetary{session:%Y%m%d}a.htm"
    return fed.urls(session)["broadcast"]


def statement_issue(body):
    page = BeautifulSoup(body, "html.parser")
    headings = [
        tag
        for tag in page.select("h3.title")
        if tag.get_text(" ", strip=True) == "Federal Reserve issues FOMC statement"
    ]
    if len(headings) != 1:
        raise ValueError("Expected one official FOMC statement headline")
    heading = headings[0]
    issue = heading.find_previous_sibling("p", class_="article__time")
    if issue is None:
        raise ValueError("The statement has no publication date")
    day = datetime.strptime(issue.get_text(" ", strip=True), "%B %d, %Y").date()
    release = heading.find_next_sibling("p", class_="releaseTime")
    printed_release_at = None
    if release is not None:
        label = " ".join(" ".join(release.find_all(string=True, recursive=False)).split())
        clock = RELEASE_CLOCK.fullmatch(label)
        if clock:
            local = datetime.strptime(f"{clock[1]} {clock[2].replace('.', '')}", "%I:%M %p")
            printed = datetime.combine(day, local.time(), fed.EASTERN)
            if printed.tzname() == clock[3]:
                printed_release_at = printed.astimezone(UTC).isoformat()
    return {"page_session_et": day.isoformat(), "printed_release_at_utc": printed_release_at}


def capture(folder, session, checkpoint):
    response = request(endpoint(session, checkpoint))
    requested = stamp(response["requested_at_utc"])
    path = quotes.checked_path(folder / f"{requested:{FILE_STAMP}}.json")
    publish(path, response)
    return path


def read_receipt(path, session, checkpoint, as_of):
    raw = safe_read(path)
    record = json.loads(raw)
    body, received = verify_response(record, endpoint(session, checkpoint), as_of)
    if body is None:
        return None
    requested = stamp(record["requested_at_utc"])
    if path.stem != f"{requested:{FILE_STAMP}}":
        raise ValueError("Fed request time disagrees with its receipt filename")
    evidence = {
        "received_at_utc": received.isoformat(),
        "requested_at_utc": requested.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "http_status": record["http_status"],
    }
    if record["http_status"] == 404 and checkpoint == "statement" and record["error"] is None:
        return {**evidence, "status": "candidate_url_not_found"}
    if record["http_status"] != 200 or record["error"] is not None:
        return {**evidence, "status": "response_unavailable", "error": record["error"]}
    issue = (
        statement_issue(body) if checkpoint == "statement" else fed.broadcast_issue(body, session)
    )
    status = (
        "target_observed" if issue["page_session_et"] == session.isoformat() else "other_session"
    )
    return {**evidence, **issue, "status": status}


def audit(folder, session, checkpoint, as_of):
    observations, invalid = [], []
    for path in sorted(folder.glob("*.json")):
        if not RECEIPT_FILE.fullmatch(path.name):
            continue
        requested = datetime.strptime(path.stem, FILE_STAMP).replace(tzinfo=UTC)
        if requested > as_of:
            continue
        try:
            item = read_receipt(path, session, checkpoint, as_of)
        except (OSError, KeyError, TypeError, ValueError) as error:
            invalid.append({"attempt": path.stem, "reason": str(error)})
        else:
            if item is not None:
                observations.append(item)
    observations.sort(key=lambda item: item["received_at_utc"])
    first = next((item for item in observations if item["status"] == "target_observed"), None)
    prior = [
        item
        for item in observations
        if item["status"] in {"candidate_url_not_found", "other_session"}
        and first is not None
        and item["received_at_utc"] < first["received_at_utc"]
    ]
    return {
        "scope": "fomc_public_page_local_receipts",
        "target_session_et": session.isoformat(),
        "checkpoint": checkpoint,
        "url": endpoint(session, checkpoint),
        "first_target_page_receipt": first,
        "last_non_target_page_receipt_before_first": prior[-1] if prior else None,
        "latest_page_receipt": observations[-1] if observations else None,
        "actual_press_conference_start": "unmeasured",
        "observations": observations,
        "invalid_attempts": invalid,
    }


def poll(root, folder, session, checkpoint, expected):
    checked_at = now_utc()
    plan = quotes.plan(root, session, checkpoint, checked_at)
    if stamp(plan["scheduled_mark_utc"]) != expected:
        raise ValueError("The public observation slot disagrees with the verified Fed calendar")
    start, end = expected - BEFORE, expected + AFTER
    if not start - BEFORE - POLL_INTERVAL <= checked_at < end:
        raise ValueError("Start the Fed public-page observer near the scheduled slot")
    due = start
    while due <= end:
        wait = (due - now_utc()).total_seconds()
        if wait > 0:
            sleep(wait)
        if now_utc() < due + POLL_INTERVAL:
            capture(folder, session, checkpoint)
        due += POLL_INTERVAL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("probe", "poll", "audit"))
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--checkpoint", required=True, choices=quotes.SLOTS)
    parser.add_argument("--expected-at", type=stamp)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    now = now_utc()
    if (args.mode == "poll") != (args.expected_at is not None):
        parser.error("Polling requires the --expected-at UTC slot")
    if args.as_of is not None and (args.mode != "audit" or args.as_of > now):
        parser.error("--as-of must be a past cutoff in audit mode")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        session, checkpoint = args.session, args.checkpoint
        folder = quotes.checked_path(root / ARCHIVE / session.isoformat() / checkpoint)
        if args.mode == "probe":
            capture(folder, session, checkpoint)
        if args.mode == "poll":
            poll(root, folder, session, checkpoint, args.expected_at)
        result = audit(folder, session, checkpoint, args.as_of or now_utc())
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return 3 if args.mode == "poll" and result["first_target_page_receipt"] is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
