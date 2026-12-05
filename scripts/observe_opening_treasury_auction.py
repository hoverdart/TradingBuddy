"""Observe the December 8 nominal 10-year reopening for the December 9 opening."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time
from pathlib import Path
from urllib.parse import urlencode

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import publish_timed_report, read_timed_report
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response
from pypdf.errors import PyPdfError
from treasury_auction_source import ARCHIVE, EASTERN, TREASURY_DIRECT, result_document

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

OPENING = date(2026, 12, 9)
AUCTION = date(2026, 12, 8)
PRIOR_AUCTION = date(2026, 11, 10)
CUSIP = "91282CRX1"
SEARCH = "https://www.treasurydirect.gov/TA_WS/securities/search?" + urlencode(
    {"format": "json", "cusip": CUSIP}
)
PROSPECTIVE = ARCHIVE / "prospective" / AUCTION.isoformat()
TERMS = {
    "previous": (PRIOR_AUCTION, date(2026, 11, 16), "10-Year", "No"),
    "latest": (AUCTION, date(2026, 12, 15), "9-Year 11-Month", "Yes"),
}
CUTOFF = datetime.combine(OPENING, time(10), EASTERN).astimezone(UTC)
SLOTS = {
    "post_close": (AUCTION, time(13, 5), time(13, 12)),
    "afternoon_retry": (AUCTION, time(13, 20), time(13, 31)),
    "late_day_retry": (AUCTION, time(15, 15), time(15, 30)),
    "morning_retry": (OPENING, time(9, 55), time(10)),
    "review": (OPENING, time(10, 5), time(10, 15)),
}
UNREADABLE = (KeyError, TypeError, ValueError, PyPdfError)


def due_slot(now):
    local = now.astimezone(EASTERN)
    return next(
        (
            slot
            for slot, (day, start, end) in SLOTS.items()
            if local.date() == day and start <= local.time() < end
        ),
        None,
    )


def auction_close(day):
    return datetime.combine(day, time(13), EASTERN).astimezone(UTC)


def preflight_ready(now):
    return auction_close(PRIOR_AUCTION) < now < auction_close(AUCTION)


def result_spec(rows, role):
    day, issue, term, reopened = TERMS[role]
    (row,) = (
        row
        for row in rows
        if row["cusip"] == CUSIP and row["competitiveAuctionCloseDate"] == f"{day}T00:00:00"
    )
    if (
        row["issueDate"] != f"{issue}T00:00:00"
        or row["securityType"] != "Note"
        or row["originalSecurityTerm"] != "10-Year"
        or row["securityTerm"] != term
        or row["reopening"] != reopened
        or row["inflationProtected"] != "No"
        or row["competitiveAuctionCloseTime"] != "01:00 PM"
    ):
        raise ValueError(f"Unexpected TreasuryDirect identity for the {role} auction")
    filename = row["treasuryAuctionResultsPressReleaseFileName"]
    if not filename:
        return None
    if re.fullmatch(rf"R_{day:%Y%m%d}_\d+\.pdf", filename) is None:
        raise ValueError(f"Invalid Treasury result filename for {day}")
    return f"{TREASURY_DIRECT}/{day.year}/{filename}", {
        "auction_date": str(day),
        "issue_date": str(issue),
        "cusip": CUSIP,
        "security_term": term,
        "comp_accepted": int(row["subtotalCompetitiveParAwardedInsideOfOfferingAmount"])
        + int(row["subtotalCompetitiveParAwardedOutsideOfOfferingAmount"]),
        "primary_dealer_accepted": int(row["primaryDealersCompetitiveParAwarded"]),
        "direct_bidder_accepted": int(row["directBiddersCompetitiveParAwarded"]),
        "indirect_bidder_accepted": int(row["indirectBiddersCompetitiveParAwarded"]),
    }


def received_body(response, url, as_of):
    body, received = verify_response(response, url, as_of)
    if body is None:
        raise ValueError("Treasury response arrived after archive publication")
    if response["http_status"] != 200 or response["error"] is not None:
        return None, received
    return body, received


def slot_roles(slot):
    return ("previous",) if slot == "preflight" else tuple(TERMS)


def inspect_attempt(attempt, slot, available):
    search = attempt["search"]
    pdfs = attempt["results"]
    requested = stamp(search["requested_at_utc"])
    allowed = preflight_ready(requested) if slot == "preflight" else due_slot(requested) == slot
    roles = slot_roles(slot)
    if not allowed or pdfs.keys() - set(roles):
        raise ValueError("Treasury request or document falls outside its observation slot")
    body, search_received = received_body(search, SEARCH, available)
    if body is None:
        return {
            role: {"status": "search_unavailable", "http_status": search["http_status"]}
            for role in roles
        }
    results = {}
    for role in roles:
        try:
            spec = result_spec(json.loads(body), role)
            if spec is None:
                status = {"status": "result_pending"}
            elif role not in pdfs:
                status = {"status": "document_unavailable"}
            else:
                url, row = spec
                response = pdfs[role]
                raw, received = received_body(response, url, available)
                if stamp(response["requested_at_utc"]) < search_received:
                    raise ValueError("Treasury PDF request precedes its result index response")
                if raw is None:
                    status = {
                        "status": "document_unavailable",
                        "http_status": response["http_status"],
                    }
                else:
                    awards, created = result_document(raw, row)
                    if not auction_close(TERMS[role][0]) <= created <= received:
                        raise ValueError(
                            "Treasury result PDF creation is outside its observed window"
                        )
                    status = {
                        "status": "verified_result",
                        "auction_date_et": row["auction_date"],
                        "awards_usd": awards,
                        "pdf_created_utc": created.isoformat(),
                        "response_received_at_utc": received.isoformat(),
                        "pdf_sha256": response["body_sha256"],
                    }
        except UNREADABLE as error:
            status = {"status": "unverified_result", "reason": str(error)}
        results[role] = status
    return results


def audit(folder, as_of):
    attempts = []
    for slot in ("preflight", *SLOTS):
        marker = read_timed_report(checked_path(folder / f"{slot}.json"), as_of)
        if marker is not None:
            raw, available = marker
            attempts.append((available, slot, inspect_attempt(json.loads(raw), slot, available)))
    first, visible = {}, {}
    for available, slot, documents in sorted(attempts):
        visible[slot] = {"available_at_utc": available.isoformat(), "results": documents}
        for role, doc in documents.items():
            if doc["status"] == "verified_result":
                first.setdefault(
                    role, {**doc, "slot": slot, "available_at_utc": available.isoformat()}
                )
    pair = (
        max(stamp(doc["available_at_utc"]) for doc in first.values())
        if first.keys() == TERMS.keys()
        else None
    )
    return {
        "opening_session_et": OPENING.isoformat(),
        "opening_cutoff_utc": CUTOFF.isoformat(),
        "expected_cusip": CUSIP,
        "first_verified_results": first,
        "pair_available_by_cutoff": pair is not None and pair <= CUTOFF,
        "first_verified_pair_at_utc": pair.isoformat() if pair else None,
        "attempts": visible,
    }


def capture(folder, slot):
    path = checked_path(folder / f"{slot}.json")
    if not path.exists():
        search = request(SEARCH)
        raw, _ = received_body(search, SEARCH, now_utc())
        pdfs = {}
        if raw is not None:
            for role in slot_roles(slot):
                try:
                    spec = result_spec(json.loads(raw), role)
                except UNREADABLE:
                    continue  # The raw search response will be classified during replay.
                if spec is not None:
                    pdfs[role] = request(spec[0])
        publish(path, {"search": search, "results": pdfs})
    raw = json.loads(path.read_bytes())
    inspect_attempt(raw, slot, now_utc())
    publish_timed_report(path, raw)


def observe(folder, mode, now):
    slot = ("preflight" if preflight_ready(now) else None) if mode == "preflight" else due_slot(now)
    if slot is None:
        return {"status": "outside_pilot_window", "as_of_utc": now.isoformat()}
    before = audit(folder, now)
    if slot in before["attempts"] or before["first_verified_pair_at_utc"] is not None:
        return {"slot": slot, "capture_attempted": False, "opening": before}
    started = now_utc()
    allowed = preflight_ready(started) if mode == "preflight" else due_slot(started) == slot
    if not allowed:
        return {"status": "outside_pilot_window", "as_of_utc": started.isoformat()}
    capture(folder, slot)
    return {"slot": slot, "capture_attempted": True, "opening": audit(folder, now_utc())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of applies to current or earlier status checks")
    try:
        folder = checked_path(_check(args.root, collection=True) / PROSPECTIVE)
        result = (
            audit(folder, args.as_of or now)
            if args.mode == "status"
            else observe(folder, args.mode, now)
        )
    except (OSError, *UNREADABLE) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
