"""Archive dated New York Fed morning repo responses for the December 7 opening."""

import argparse
import json
from datetime import UTC, date, datetime, time
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import publish_timed_report, read_timed_report
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response
from standing_repo_source import (
    API,
    ARCHIVE,
    EASTERN,
    MORNING_CLOSE,
    morning_results,
    search_params,
)

from tradingbuddy.data.access import _check

OPENING = date(2026, 12, 7)
BASELINE = date(2026, 12, 4)
SLOTS = {
    "before_operation_close": (time(8, 28), MORNING_CLOSE),
    "after_operation_close": (time(8, 33), time(8, 38)),
    "morning_retry": (time(8, 42), time(8, 47)),
    "before_cutoff": (time(9, 55), time(10)),
    "after_cutoff": (time(10, 5), time(10, 15)),
}
UNREADABLE = (KeyError, OSError, TypeError, ValueError, OverflowError)


def cutoff_for(day):
    return datetime.combine(day, time(10), EASTERN).astimezone(UTC)


def due_slot(now):
    local = now.astimezone(EASTERN)
    if local.date() != OPENING:
        return None
    return next((slot for slot, (start, end) in SLOTS.items() if start <= local.time() < end), None)


def results_url(session):
    return f"{API}?{urlencode(search_params(session, session))}"


def inspect(raw, session, slot, available):
    envelope = json.loads(raw)
    if envelope["opening_session_et"] != session.isoformat() or envelope["slot"] != slot:
        raise ValueError("Standing repo receipt names the wrong session or slot")
    response = envelope["response"]
    started = stamp(response["requested_at_utc"])
    if slot == "baseline":
        if session != BASELINE or started <= cutoff_for(BASELINE):
            raise ValueError("Standing repo baseline is a retrospective check")
    elif session != OPENING or due_slot(started) != slot:
        raise ValueError("Standing repo request started outside its scheduled window")
    body, received = verify_response(response, results_url(session), available)
    if body is None:
        raise ValueError("Standing repo publication precedes the HTTP receipt")
    evidence = {
        "available_at_utc": available.isoformat(),
        "http_received_at_utc": received.isoformat(),
        "http_status": response["http_status"],
        "body_sha256": response["body_sha256"],
    }
    if response["http_status"] != 200 or response["error"] is not None:
        return {**evidence, "status": "http_unavailable", "error": response["error"]}
    try:
        result = morning_results(body, session, session).get(session)
        if result and stamp(result["archive_last_updated_at_utc_assuming_eastern"]) > received:
            raise ValueError("Standing repo archive update clock follows the recorded body receipt")
    except UNREADABLE as error:
        return {**evidence, "status": "unverified_result", "reason": str(error)}
    if result is None:
        return {**evidence, "status": "morning_result_missing"}
    return {**evidence, "status": "verified_result", "operation": result}


def receipt_path(root, session, slot):
    return checked_path(root / ARCHIVE / "prospective" / session.isoformat() / f"{slot}.json")


def audit(root, session, as_of):
    attempts = {}
    slots = ("baseline",) if session == BASELINE else SLOTS
    for slot in slots:
        publication = read_timed_report(receipt_path(root, session, slot), as_of)
        if publication is not None:
            raw, available = publication
            attempts[slot] = {
                "response_receipt_sha256": sha256(raw).hexdigest(),
                **inspect(raw, session, slot, available),
            }
    cutoff = cutoff_for(session)
    verified = sorted(
        (stamp(row["available_at_utc"]), slot)
        for slot, row in attempts.items()
        if row["status"] == "verified_result"
    )
    first = verified[0][0] if verified else None
    eligible = [slot for available, slot in verified if available <= cutoff]
    selected = None
    if eligible:
        slot = eligible[-1]
        selected = {"slot": slot, **attempts[slot]}
    if first is not None:
        status = "verified_by_cutoff" if first <= cutoff else "observed_late"
    else:
        status = "pending" if as_of < cutoff else "missing_at_cutoff"
    return {
        "opening_session_et": session.isoformat(),
        "opening_cutoff_utc": cutoff.isoformat(),
        "status": status,
        "first_verified_result_at_utc": first.isoformat() if first is not None else None,
        "latest_verified_result_by_cutoff": selected,
        "attempts": attempts,
    }


def capture(root, session, slot):
    path = receipt_path(root, session, slot)
    now = now_utc()
    if slot != "baseline" and due_slot(now) != slot:
        return {"status": "outside_pilot_window"}
    if read_timed_report(path, now) is None:
        if path.exists():
            envelope = json.loads(path.read_bytes())
        else:
            envelope = {
                "opening_session_et": session.isoformat(),
                "slot": slot,
                "response": request(results_url(session)),
            }
        inspect(json.dumps(envelope), session, slot, now_utc())
        publish_timed_report(path, envelope)
    return audit(root, session, now_utc())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("status", "preflight", "run-due"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, choices=(BASELINE, OPENING))
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.mode != "status" and (args.session is not None or args.as_of is not None):
        parser.error("Collection uses the planned session and current clock")
    if args.as_of is not None and args.as_of > now:
        parser.error("The read clock cannot be in the future")
    try:
        root = _check(args.root, collection=True)
        if args.mode == "status":
            result = audit(root, args.session or OPENING, args.as_of or now)
        elif args.mode == "preflight":
            result = capture(root, BASELINE, "baseline")
        elif slot := due_slot(now):
            result = capture(root, OPENING, slot)
        else:
            result = {"status": "outside_pilot_window"}
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
