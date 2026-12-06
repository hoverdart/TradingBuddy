"""Collect bounded XLI and SPY IEX receipts alongside the December wholesale release."""

import argparse
import json
from datetime import UTC, timedelta
from pathlib import Path
from tempfile import mkdtemp

import observe_iex_market_window as windows
import observe_wholesale_release as publisher
from audit_wholesale_vintages import UNREADABLE
from check_forward_coverage import DEFAULT_ROOT
from observe_eia_release_quotes import BAR_GRACE
from opening_receipt_publication import checked, publish_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

SESSION = publisher.RELEASE.date()
MARK = publisher.RELEASE.astimezone(UTC)
MINUTE = timedelta(minutes=1)
SYMBOLS = ("XLI", "SPY")
EDITION_FIELDS = (
    "release_number",
    "inventory_current_millions",
    "inventory_prior_millions",
    "inventory_month_change_percent",
    "sales_current_millions",
    "sales_prior_millions",
    "sales_month_change_percent",
)


def plan():
    (session,) = schedule(str(SESSION), str(SESSION)).itertuples()
    start, end = MARK + 3 * MINUTE, MARK + 25 * MINUTE
    if not session.open < MARK < start < end < session.close:
        raise ValueError("The wholesale IEX window must fit in the regular session")
    return {
        "session_date_et": SESSION.isoformat(),
        "mark_utc": MARK.isoformat(),
        "launch_utc": (start - MINUTE).isoformat(),
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "capture_deadline_utc": (end + BAR_GRACE).isoformat(),
        "readout_launch_utc": (MARK + 27 * MINUTE).isoformat(),
        "readout_end_exclusive_utc": (MARK + 28 * MINUTE).isoformat(),
        "symbols": list(SYMBOLS),
    }


def publisher_at(observed, cutoff):
    available = {name: edition for name, (clock, edition) in observed.items() if clock <= cutoff}
    return {
        "verified_pairs": list(available),
        "published_values_disagree": len(set(available.values())) > 1,
    }


def readout(archive, attempt, slot, cutoff):
    try:
        report = publisher.replay(
            checked(archive / "scheduled" / str(SESSION)),
            checked(archive / "baselines" / publisher.EDITION),
            cutoff,
        )
    except UNREADABLE as error:
        report = {"status": "invalid_archive", "reason": str(error)}
    observed = {
        name: (
            stamp(row["available_at_utc"]),
            tuple(row[field] for field in EDITION_FIELDS),
        )
        for name, row in report.get("attempts", {}).items()
        if row["status"] == "verified" and "revision" in row
    }
    try:
        market, evidence = windows.read_observation(attempt, slot, cutoff)
    except UNREADABLE as error:
        market, evidence = {"status": "invalid_archive", "reason": str(error)}, None
    timeline = (
        [
            {**snapshot, "wholesale_at_cutoff": publisher_at(observed, minute)}
            for minute, snapshot in windows.minute_coverage(slot, evidence)
        ]
        if evidence is not None
        else []
    )
    return {
        "scope": "c24_wholesale_and_iex_input_coverage_v1",
        "as_of_utc": cutoff.isoformat(),
        "window": slot,
        "wholesale": report,
        "market": market,
        "minute_boundary_reconstruction": timeline,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("plan", "preflight", "run-due", "status", "run-readout-due")
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past --as-of clock")
    try:
        slot = plan()
        archive = checked(_check(args.root, collection=True) / publisher.ARCHIVE)
        market = checked(archive / "post-release-iex")
        attempt = checked(market / "scheduled" / str(SESSION))
        if args.mode == "plan":
            report = slot
        elif args.mode == "preflight":
            parent = checked(market / "preflight")
            parent.mkdir(parents=True, exist_ok=True)
            folder = Path(mkdtemp(dir=parent))
            report = {
                **windows.capture(folder / "capture", slot, preflight=True),
                "archive": folder.name,
            }
        elif args.mode == "run-due":
            report = windows.run_due(attempt, slot, clock)
        elif args.mode == "status":
            report = readout(archive, attempt, slot, args.as_of or clock)
        elif stamp(slot["readout_launch_utc"]) <= clock < stamp(slot["readout_end_exclusive_utc"]):
            report = readout(archive, attempt, slot, clock)
            path = checked(market / "readouts" / f"{clock:%Y%m%dT%H%M%S%fZ}.json")
            publish_timed_report(path, report)
            report = {
                "status": "readout_recorded",
                "archive": path.name,
                "market_status": report["market"]["status"],
                "minute_boundaries": len(report["minute_boundary_reconstruction"]),
            }
        else:
            report = {"status": "outside_readout_window"}
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "subscription_acknowledged")
    except (*UNREADABLE, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
