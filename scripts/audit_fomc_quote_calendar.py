"""Retain Fed calendar and broadcast-page receipts for a scheduled FOMC study."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, request, stamp, verify_response
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/fomc-quote-calendar-v1")
EASTERN = ZoneInfo("America/New_York")
FED_URL = "https://www.federalreserve.gov"
MEETING_DAYS = re.compile(r"(\d{1,2})\s*[-–]\s*(\d{1,2})(\*)?")
SLOT_NAMES = {"FOMC Meeting": "meeting_slot", "FOMC Press Conference": "press_conference_slot"}


def urls(session):
    return {
        "monthly": f"{FED_URL}/newsevents/{session:%Y}-{session.strftime('%B').lower()}.htm",
        "annual": f"{FED_URL}/monetarypolicy/fomccalendars.htm",
        "broadcast": f"{FED_URL}/live-broadcast.htm",
    }


def numeric_month_url(session):
    return f"{FED_URL}/newsevents/{session:%Y-%m}.htm"


def monthly_slots(body, session):
    page = BeautifulSoup(body, "html.parser")
    title = f"Federal Reserve Board - Calendar: {session:%B %Y}"
    if not page.title or page.title.get_text(strip=True) != title:
        raise ValueError("Fed monthly calendar has the wrong month")
    slots = {}
    for row in page.select(".row"):
        name = row.select_one(":scope > .col-xs-7 > p")
        day = row.select_one(":scope > .col-xs-3 > p")
        if name is None or day is None or day.get_text(strip=True) != str(session.day):
            continue
        key = SLOT_NAMES.get(name.get_text(" ", strip=True))
        if key is None:
            continue
        clock = row.select_one(":scope > .col-xs-2 > p")
        if key in slots or clock is None:
            raise ValueError("Fed calendar has ambiguous event clocks")
        clock_text = clock.get_text(" ", strip=True).replace(".", "")
        mark = datetime.combine(session, datetime.strptime(clock_text, "%I:%M %p").time(), EASTERN)
        slots[key] = mark.astimezone(UTC).isoformat()
    if (
        slots.keys() != set(SLOT_NAMES.values())
        or slots["meeting_slot"] >= slots["press_conference_slot"]
    ):
        raise ValueError("Expected distinct meeting and press-conference slots on the target date")
    return slots


def annual_meeting(body, session):
    page = BeautifulSoup(body, "html.parser")
    panels = [
        header.parent.parent
        for header in page.select(".panel-heading h4")
        if header.get_text(" ", strip=True) == f"{session.year} FOMC Meetings"
    ]
    if len(panels) != 1:
        raise ValueError("Fed annual calendar does not identify one target year")
    matching = []
    for row in panels[0].select(".fomc-meeting"):
        month = row.select_one(".fomc-meeting__month")
        if month is None or month.get_text(" ", strip=True) != session.strftime("%B"):
            continue
        days = row.select_one(".fomc-meeting__date")
        match = MEETING_DAYS.fullmatch(days.get_text(" ", strip=True)) if days else None
        if match and int(match[2]) == session.day and int(match[1]) == session.day - 1:
            matching.append((session.replace(day=int(match[1])), bool(match[3])))
    if len(matching) != 1:
        raise ValueError("Target date must end one scheduled two-day FOMC meeting")
    ((begin, projections_planned),) = matching
    return {"starts_on": begin.isoformat(), "economic_projections_planned": projections_planned}


def broadcast_issue(body, session):
    page = BeautifulSoup(body, "html.parser")
    titles = [
        h for h in page.select("h3") if h.get_text(" ", strip=True) == "FOMC Press Conference"
    ]
    if len(titles) != 1:
        raise ValueError("Broadcast page has no unique FOMC conference title")
    edition = titles[0].find_next_sibling("p")
    if edition is None:
        raise ValueError("Broadcast page has no FOMC conference date")
    day = datetime.strptime(edition.get_text(" ", strip=True), "%B %d, %Y").date()
    return {"page_session_et": day.isoformat(), "page_matches_target": day == session}


def replay(raw, session, checked_at):
    records = json.loads(raw)
    sources = urls(session)
    initial_month = records.pop("monthly_named_attempt", None)
    if records.keys() != sources.keys():
        raise ValueError("Fed calendar archive has unexpected sources")
    if initial_month is not None:
        _, original_received = verify_response(initial_month, sources["monthly"], checked_at)
        if (
            initial_month["http_status"] != 404
            or initial_month["error"] is not None
            or original_received > stamp(records["monthly"]["requested_at_utc"])
        ):
            raise ValueError("Fed calendar fallback disagrees with its original request")
        sources["monthly"] = numeric_month_url(session)
    readings = {}
    parsers = {"monthly": monthly_slots, "annual": annual_meeting, "broadcast": broadcast_issue}
    for name, url in sources.items():
        record = records[name]
        body, received = verify_response(record, url, checked_at)
        if body is None:
            readings[name] = {"status": "not_observed"}
            continue
        evidence = {
            "url": url,
            "received_at_utc": received.isoformat(),
            "body_sha256": record["body_sha256"],
        }
        if record["http_status"] != 200 or record["error"] is not None:
            readings[name] = {
                **evidence,
                "status": "unavailable",
                "http_status": record["http_status"],
            }
            continue
        try:
            parsed = parsers[name](body, session)
        except ValueError as error:
            readings[name] = {**evidence, "status": "unverifiable", "reason": str(error)}
        else:
            readings[name] = {**evidence, "status": "observed", **parsed}

    day = session.isoformat()
    (market,) = schedule(day, day).itertuples()
    monthly = readings["monthly"]
    calendar_ready = monthly["status"] == readings["annual"]["status"] == "observed"
    if calendar_ready and not (
        market.open
        < stamp(monthly["meeting_slot"])
        < stamp(monthly["press_conference_slot"])
        < market.close
    ):
        raise ValueError("Fed calendar slots fall outside the regular equity session")
    return {
        "scope": "fomc_scheduled_quote_study_calendar",
        "session_date_et": day,
        "status": "calendar_verified" if calendar_ready else "calendar_unverified",
        "market_open_utc": market.open.isoformat(),
        "market_close_utc": market.close.isoformat(),
        "sources": readings,
        "source_receipt_sha256": sha256(raw).hexdigest(),
        "actual_statement_receipt": "unmeasured",
        "actual_press_conference_start": "unmeasured",
    }


def capture(folder, session):
    sources = urls(session)
    with ThreadPoolExecutor() as pool:
        records = dict(zip(sources, pool.map(request, sources.values()), strict=True))
    monthly = records["monthly"]
    if monthly["http_status"] == 404 and monthly["error"] is None:
        records["monthly_named_attempt"] = monthly
        records["monthly"] = request(numeric_month_url(session))
    path = folder / f"{now_utc():%Y%m%dT%H%M%S%fZ}.json"
    publish(path, records)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Retain a new set of Fed responses")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        folder = root / ARCHIVE / args.session.isoformat()
        if not root.is_dir() or _check(folder, collection=True) != folder:
            raise ValueError("Expected a private nonsymlinked Fed receipt archive")
        if args.fetch:
            path = capture(folder, args.session)
        else:
            paths = sorted(folder.glob("*.json"))
            if not paths:
                raise ValueError("No Fed calendar receipts have been retained for the target date")
            path = paths[-1]
        result = replay(safe_read(path), args.session, now_utc())
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "calendar_verified" else 3


if __name__ == "__main__":
    raise SystemExit(main())
