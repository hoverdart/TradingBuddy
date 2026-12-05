"""Run the bounded December 7–11 prospective Cboe close-availability pilot."""

import argparse
import json
from datetime import date, time
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from observe_cboe_term_closes import (
    ARCHIVE,
    EASTERN,
    OPENING_CUTOFF,
    audit,
    capture,
    session_window,
)
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

SESSIONS = tuple(date(2026, 12, day) for day in range(7, 12))
EARLY = time(9, 35)
NEAR_CUTOFF = time(9, 55)
REVIEW = time(10, 5)


def due_slot(now):
    eastern = now.astimezone(EASTERN)
    clock = eastern.time()
    if eastern.date() not in SESSIONS:
        return None
    if EARLY <= clock < NEAR_CUTOFF:
        return "early"
    if NEAR_CUTOFF <= clock < OPENING_CUTOFF:
        return "near_cutoff"
    if clock >= REVIEW:
        return "review"
    return None


def run_due(archive, now):
    day = now.astimezone(EASTERN).date()
    slot = due_slot(now)
    if slot is None:
        return {"status": "outside_pilot_window", "as_of_utc": now.isoformat()}
    folder = checked_path(archive / day.isoformat())
    receipt = checked_path(folder / f"pilot-{slot}.json")
    if receipt.exists():
        return json.loads(receipt.read_bytes())

    before = audit(folder, day, now)
    should_capture = slot != "review" or not before["pair_available_by_cutoff"]
    if should_capture:
        prior, eligible_from, _ = session_window(day)
        capture(folder, prior, eligible_from)
    result = {
        "scope": "cboe_term_close_availability_week_pilot",
        "slot": slot,
        "started_at_utc": now.isoformat(),
        "capture_attempted": should_capture,
        "opening_audit": audit(folder, day, now_utc()),
    }
    publish(receipt, result)
    return result


def status(archive, as_of):
    openings = {}
    for day in SESSIONS:
        report = audit(checked_path(archive / day.isoformat()), day, as_of)
        if report["pair_available_by_cutoff"]:
            state = "pair_observed_by_cutoff"
        elif not report["cutoff_elapsed"]:
            state = "pending"
        elif report["first_late_pair_at_utc"] is not None:
            state = "pair_observed_late"
        else:
            state = "pair_missing_at_cutoff"
        openings[day.isoformat()] = {
            "status": state,
            "prior_session_et": report["prior_session_et"],
            "opening_cutoff_utc": report["opening_cutoff_utc"],
            "pair_available_at_utc": report["pair_available_at_utc"],
            "first_late_pair_at_utc": report["first_late_pair_at_utc"],
            "attempts_visible": report["attempts_visible"],
        }
    return {"as_of_utc": as_of.isoformat(), "openings": openings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode == "run-due" or args.as_of > now):
        parser.error("--as-of applies only to current or earlier status clocks")
    try:
        archive = checked_path(_check(args.root, collection=True) / ARCHIVE)
        result = (
            run_due(archive, now) if args.mode == "run-due" else status(archive, args.as_of or now)
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
