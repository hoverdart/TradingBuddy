"""Replay the shared dated Fed H.8 receipt for the December 7–11 XLF openings."""

import argparse
import json
from datetime import UTC, date, datetime, time
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

from check_forward_coverage import DEFAULT_ROOT
from h8_source import ARCHIVE, WEEK, board_weeks, release_url
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, stamp, verify_response

from tradingbuddy.data.access import _check

SESSIONS = tuple(date(2026, 12, day) for day in range(7, 12))
RELEASE = date(2026, 12, 4)
EASTERN = ZoneInfo("America/New_York")
PROSPECTIVE = ARCHIVE / "prospective" / SESSIONS[0].isoformat()
STAMP = "%Y%m%dT%H%M%S%fZ"


def cutoff_for(session):
    return datetime.combine(session, time(10), EASTERN).astimezone(UTC)


def replay_receipt(folder, path, available):
    raw_check = checked_path(path).read_bytes()
    proof = json.loads(raw_check)
    claimed_receipt = stamp(proof["download_received_at_utc"])
    response_path = checked_path(folder / f"board-{claimed_receipt:{STAMP}}.json")
    raw_response = response_path.read_bytes()
    response_digest = sha256(raw_response).hexdigest()
    if response_digest != proof["response_sha256"]:
        raise ValueError("H.8 Board response checksum mismatch")
    response = json.loads(raw_response)
    body, received = verify_response(response, release_url(RELEASE), available)
    if (
        body is None
        or received != claimed_receipt
        or stamp(response["requested_at_utc"]).astimezone(EASTERN).date() < RELEASE
        or response["http_status"] != 200
        or response["error"] is not None
    ):
        raise ValueError("H.8 Board response disagrees with the archived receipt clocks or release")
    try:
        weeks = board_weeks(body, RELEASE)
    except InvalidOperation as error:
        raise ValueError("Invalid numeric level in the archived H.8 release") from error
    latest = max(weeks)
    expected = {
        "scope": "h8_weekly_loan_and_deposit_input_coverage",
        "session_date_et": SESSIONS[0].isoformat(),
        "cutoff_utc": cutoff_for(SESSIONS[0]).isoformat(),
        "board_release_date_et": RELEASE.isoformat(),
        "download_received_at_utc": received.isoformat(),
        "parsed_available_at_utc": available.isoformat(),
        "reference_wednesday": latest.isoformat(),
        "previous_wednesday": (latest - WEEK).isoformat(),
        "verified_legs": list(weeks[latest]),
        "response_sha256": response_digest,
    }
    if proof != expected:
        raise ValueError("H.8 archived verification disagrees with the Board release replay")
    return {**proof, "verification_sha256": sha256(raw_check).hexdigest()}


def audit(root, session, as_of):
    if session not in SESSIONS:
        raise ValueError("Opening is outside the December 7–11 H.8 pilot")
    folder = checked_path(root / PROSPECTIVE)
    cutoff = cutoff_for(session)
    evidence = None
    path = min(folder.glob("check-*.json"), default=None)
    if path is not None:
        available = datetime.strptime(path.stem.removeprefix("check-"), STAMP).replace(tzinfo=UTC)
        if path.stem != f"check-{available:{STAMP}}":
            raise ValueError("H.8 verification filename has an invalid clock")
        if available <= as_of:
            evidence = replay_receipt(folder, path, available)
    verified_at = stamp(evidence["parsed_available_at_utc"]) if evidence is not None else None
    return {
        "opening_session_et": session.isoformat(),
        "opening_cutoff_utc": cutoff.isoformat(),
        "expected_release_date_et": RELEASE.isoformat(),
        "both_weeks_verified_by_cutoff": verified_at is not None and verified_at <= cutoff,
        "first_verified_pair_at_utc": verified_at.isoformat() if verified_at else None,
        "first_verified_receipt": evidence,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", required=True, type=date.fromisoformat, choices=SESSIONS)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and args.as_of > now:
        parser.error("--as-of must be a current or earlier verification clock")
    try:
        result = audit(_check(args.root, collection=True), args.session, args.as_of or now)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
