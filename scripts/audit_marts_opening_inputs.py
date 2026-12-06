"""Audit Census and IEX receipt availability for the December C22 observation."""

import argparse
import json
from datetime import UTC, timedelta
from pathlib import Path

import observe_marts_opening as opening
import observe_marts_release as publisher
from check_forward_coverage import DEFAULT_ROOT
from observe_iex_market_window import minute_coverage, read_observation
from opening_receipt_publication import checked, publish_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

READOUT = publisher.RELEASE.replace(hour=10, minute=22).astimezone(UTC)
READOUT_END = READOUT + timedelta(minutes=2)
OTHER_RELEASES_AT = publisher.RELEASE.replace(hour=10, minute=0).astimezone(UTC)
OTHER_RELEASES = (
    "Census Manufacturing and Trade Inventories and Sales",
    "BLS Employer Costs for Employee Compensation",
)
UNREADABLE = (ArithmeticError, IndexError, KeyError, OSError, TypeError, ValueError)


def publisher_at(verified, boundary):
    available = {
        name: row for name, row in verified.items() if stamp(row["available_at_utc"]) <= boundary
    }
    values = {
        (
            row["ex_auto_current_monthly_change_percent"],
            row["ex_auto_prior_monthly_change_percent"],
        )
        for row in available.values()
    }
    return {"verified_attempts": list(available), "ex_auto_values_disagree": len(values) > 1}


def boundary_rows(slot, evidence, verified):
    return [
        {
            **snapshot,
            "census_at_cutoff": publisher_at(verified, cutoff),
            "overlapping_release_time_reached": cutoff >= OTHER_RELEASES_AT,
        }
        for cutoff, snapshot in minute_coverage(slot, evidence)
    ]


def audit(root, clock):
    archive = checked(root / publisher.ARCHIVE)
    day = opening.SESSION.isoformat()
    slot = opening.plan()
    try:
        census = publisher.replay(archive / "scheduled" / day, clock)
    except UNREADABLE as error:
        census = {"status": "invalid_archive", "reason": str(error)}
    verified = {
        name: row for name, row in census.get("attempts", {}).items() if row["status"] == "verified"
    }
    attempt = checked(archive / "opening-iex" / "scheduled" / day)
    try:
        market, evidence = read_observation(attempt, slot, clock)
    except UNREADABLE as error:
        market, evidence = {"status": "invalid_archive", "reason": str(error)}, None
    start = stamp(slot["start_utc"])
    return {
        "scope": "c22_publisher_and_iex_input_coverage_v1",
        "session_date_et": day,
        "as_of_utc": clock.isoformat(),
        "scheduled_open_utc": start.isoformat(),
        "scheduled_overlapping_releases": {
            "scheduled_at_utc": OTHER_RELEASES_AT.isoformat(),
            "releases": list(OTHER_RELEASES),
        },
        "census": census,
        "census_at_open": publisher_at(verified, start) if start <= clock else None,
        "market": market,
        "minute_boundary_reconstruction": (
            boundary_rows(slot, evidence, verified) if evidence is not None else []
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("status", "record", "run-due"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("Only status accepts a past --as-of clock")
    if args.mode == "run-due" and not READOUT <= now < READOUT_END:
        print(json.dumps({"status": "outside_readout_window"}))
        return
    try:
        root = _check(args.root, collection=True)
        if args.mode == "record" and now < stamp(opening.plan()["capture_deadline_utc"]):
            parser.error("Record the readout after the scheduled market capture deadline")
        report = audit(root, args.as_of or now)
        if args.mode != "status":
            path = root / publisher.ARCHIVE / "readouts" / f"{now:%Y%m%dT%H%M%S%fZ}.json"
            publish_timed_report(path, report)
        print(json.dumps(report, indent=2, allow_nan=False))
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
