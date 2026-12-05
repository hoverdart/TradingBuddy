"""Observe manifest-verified Treasury par curves for the December 7–11 XLF openings."""

import argparse
import json
from datetime import UTC, date, datetime, time
from decimal import InvalidOperation
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo

from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response
from treasury_curve_source import BASE, CURRENT, CURRENT_XML, MANIFEST, verify_release

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

EASTERN = ZoneInfo("America/New_York")
SESSIONS = tuple(date(2026, 12, day) for day in range(7, 12))
SLOTS = {"before_cutoff": (time(9, 45), time(10)), "review": (time(10, 12), time(10, 25))}
PRIOR_RELEASE_DATE = date(2026, 12, 7)
PRIOR_RELEASE_OPENING = date(2026, 12, 8)
PRIOR_RELEASE_SLOTS = {
    "prior_1524": (time(15, 24), time(15, 30)),
    "prior_1540": (time(15, 40), time(15, 48)),
    "prior_1555": (time(15, 55), time(16, 5)),
    "prior_1620": (time(16, 20), time(16, 30)),
    "prior_1805": (time(18, 5), time(18, 15)),
}
PATHS = (MANIFEST, CURRENT, CURRENT_XML)
ARCHIVE = Path("data/quarantine/opening-treasury-curve-observations-v1")


def previous_sessions():
    days = tuple(schedule("2026-12-04", "2026-12-11").index.date)
    if days[1:] != SESSIONS:
        raise ValueError("Treasury curve pilot dates disagree with the equity calendar")
    priors = {day: prior for prior, day in pairwise(days)}
    if priors[PRIOR_RELEASE_OPENING] != PRIOR_RELEASE_DATE:
        raise ValueError("Treasury afternoon sample must precede the next equity opening")
    return priors


def opening_cutoff(day):
    return datetime.combine(day, time(10), EASTERN).astimezone(UTC)


def due_slot(now):
    eastern = now.astimezone(EASTERN)
    windows = SLOTS if eastern.date() in SESSIONS else {}
    if eastern.date() == PRIOR_RELEASE_DATE:
        windows = {**windows, **PRIOR_RELEASE_SLOTS}
    return next(
        (slot for slot, (start, end) in windows.items() if start <= eastern.time() < end), None
    )


def inspect(responses, as_of, required):
    bodies, receipt_clocks = {}, {}
    try:
        if set(responses) != set(PATHS):
            raise ValueError("Treasury release archive has the wrong sources")
        for path in PATHS:
            response = responses[path]
            body, received = verify_response(response, f"{BASE}{path}", as_of)
            if body is None:
                raise ValueError("Treasury HTTP response arrived after the archive clock")
            if response["http_status"] != 200 or response["error"] is not None:
                raise ValueError(f"{path}: {response['error'] or response['http_status']}")
            bodies[path], receipt_clocks[path] = body, received
        effective, published = verify_release(bodies, min(receipt_clocks.values()))
    except (InvalidOperation, KeyError, ParseError, TypeError, ValueError) as error:
        return {"status": "unverified_release", "error": str(error)}
    return {
        "status": "expected_pair" if effective == required else "different_effective_date",
        "effective_date": effective.isoformat(),
        "publisher_timestamp_utc": published.isoformat(),
        "last_http_receipt_at_utc": max(receipt_clocks.values()).isoformat(),
    }


def capture(folder, slot, day, required):
    path = checked_path(folder / f"{slot}.responses.json")
    marker_path = checked_path(folder / f"{slot}.committed.json")
    if marker_path.exists():
        return
    if not path.exists():
        publish(
            path,
            {
                "opening_session_et": day.isoformat(),
                "responses": {p: request(f"{BASE}{p}") for p in PATHS},
            },
        )
    raw = path.read_bytes()
    evidence = json.loads(raw)
    if evidence["opening_session_et"] != day.isoformat():
        raise ValueError("Treasury raw response belongs to another opening")
    result = inspect(evidence["responses"], now_utc(), required)
    digest = sha256(raw).hexdigest()
    publish(
        marker_path,
        {"available_at_utc": now_utc().isoformat(), "responses_sha256": digest, "result": result},
    )


def prior_release_summary(attempts, required):
    samples = [{"slot": slot, **attempts[slot]} for slot in PRIOR_RELEASE_SLOTS if slot in attempts]
    expected = min(
        (item for item in samples if item["status"] == "expected_pair"),
        key=lambda item: stamp(item["available_at_utc"]),
        default=None,
    )
    previous = max(
        (
            item
            for item in samples
            if item["status"] == "different_effective_date"
            and item["effective_date"] < required.isoformat()
            and (
                expected is None
                or stamp(item["manifest_received_at_utc"])
                < stamp(expected["manifest_received_at_utc"])
            )
        ),
        key=lambda item: stamp(item["manifest_received_at_utc"]),
        default=None,
    )
    return {
        "last_verified_earlier_curve": previous,
        "first_verified_expected_curve": expected,
    }


def audit(folder, day, required, as_of):
    cutoff = opening_cutoff(day)
    attempts = {}
    prior_slots = PRIOR_RELEASE_SLOTS if day == PRIOR_RELEASE_OPENING else {}
    for slot in ("manual", *prior_slots, *SLOTS):
        marker_path = checked_path(folder / f"{slot}.committed.json")
        if not marker_path.exists():
            continue
        marker = json.loads(marker_path.read_bytes())
        available = stamp(marker["available_at_utc"])
        if available > as_of:
            continue
        raw = checked_path(folder / f"{slot}.responses.json").read_bytes()
        if sha256(raw).hexdigest() != marker["responses_sha256"]:
            raise ValueError(f"Treasury {slot} response archive checksum mismatch")
        evidence = json.loads(raw)
        if evidence["opening_session_et"] != day.isoformat():
            raise ValueError("Treasury raw response belongs to another opening")
        result = inspect(evidence["responses"], available, required)
        if result != marker["result"]:
            raise ValueError(f"Treasury {slot} archived release verification changed")
        attempts[slot] = {
            "available_at_utc": available.isoformat(),
            "responses_sha256": marker["responses_sha256"],
            **result,
        }
        if slot in prior_slots:
            responses = evidence["responses"]
            first_request = min(
                stamp(response["requested_at_utc"]) for response in responses.values()
            )
            manifest_received = stamp(responses[MANIFEST]["received_at_utc"])
            if (
                due_slot(first_request) != slot
                or not first_request <= manifest_received <= available
            ):
                raise ValueError(f"Treasury {slot} sample has inconsistent afternoon clocks")
            attempts[slot]["manifest_received_at_utc"] = manifest_received.isoformat()

    first = min(
        (
            stamp(item["available_at_utc"])
            for item in attempts.values()
            if item["status"] == "expected_pair"
        ),
        default=None,
    )
    return {
        "opening_session_et": day.isoformat(),
        "expected_effective_date": required.isoformat(),
        "opening_cutoff_utc": cutoff.isoformat(),
        "expected_pair_visible_by_cutoff": first is not None and first <= cutoff,
        "first_verified_pair_at_utc": first.isoformat() if first else None,
        "cutoff_elapsed": as_of >= cutoff,
        "attempts": attempts,
        **(
            {"prior_release_samples": prior_release_summary(attempts, required)}
            if attempts.keys() & prior_slots.keys()
            else {}
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "capture", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, choices=SESSIONS)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of applies only to current or earlier status clocks")
    if (args.session is None and args.mode == "capture") or (
        args.session is not None and args.mode == "run-due"
    ):
        parser.error("--session is required for capture and cannot override the scheduled date")
    try:
        root = _check(args.root, collection=True)
        priors = previous_sessions()
        if args.mode == "status":
            as_of = args.as_of or now
            selected = (args.session,) if args.session else SESSIONS
            result = {
                "as_of_utc": as_of.isoformat(),
                "openings": {
                    day.isoformat(): audit(
                        checked_path(root / ARCHIVE / day.isoformat()), day, priors[day], as_of
                    )
                    for day in selected
                },
            }
        else:
            result = observe(root, args.mode, args.session, priors, now)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return int(result.get("attempt_status") == "unverified_release")


def observe(root, mode, session, priors, now):
    local_day = now.astimezone(EASTERN).date()
    day = session if mode == "capture" else local_day
    slot = "manual" if mode == "capture" else due_slot(now)
    if slot in PRIOR_RELEASE_SLOTS:
        day = PRIOR_RELEASE_OPENING
    if slot is None or not priors[day] <= local_day <= day:
        return {"status": "outside_pilot_window", "as_of_utc": now.isoformat()}
    folder = checked_path(root / ARCHIVE / day.isoformat())
    before = audit(folder, day, priors[day], now)
    if slot == "review" and before["expected_pair_visible_by_cutoff"]:
        return {"slot": slot, "attempt_status": "already_verified_by_cutoff", "opening": before}
    if slot not in before["attempts"]:
        if slot in PRIOR_RELEASE_SLOTS and due_slot(now_utc()) != slot:
            return {"status": "outside_pilot_window", "as_of_utc": now_utc().isoformat()}
        capture(folder, slot, day, priors[day])
    after = audit(folder, day, priors[day], now_utc())
    return {"slot": slot, "attempt_status": after["attempts"][slot]["status"], "opening": after}


if __name__ == "__main__":
    raise SystemExit(main())
