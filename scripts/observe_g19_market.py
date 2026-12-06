"""Collect C23's late-session IEX inputs and pair them with observed Fed receipts."""

import argparse
import json
from datetime import UTC, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import mkdtemp

import observe_g19_release as publisher
import observe_iex_market_window as windows
from audit_g19_vintages import UNREADABLE
from check_forward_coverage import DEFAULT_ROOT
from observe_eia_release_quotes import BAR_GRACE
from opening_receipt_publication import checked, publish_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

SESSION = publisher.RELEASE.date()
MARK = publisher.RELEASE.astimezone(UTC)
MINUTE = timedelta(minutes=1)
SYMBOLS = ("XLF", "SPY")


def plan():
    (session,) = schedule(str(SESSION), str(SESSION)).itertuples()
    start, end = MARK - 5 * MINUTE, session.close.to_pydatetime()
    if not session.open <= start - MINUTE < MARK < end or end - session.open != 390 * MINUTE:
        raise ValueError("The G.19 market capture requires a full regular session")
    readout = end + 4 * MINUTE
    return {
        "session_date_et": SESSION.isoformat(),
        "mark_utc": MARK.isoformat(),
        "launch_utc": (start - MINUTE).isoformat(),
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "capture_deadline_utc": (end + BAR_GRACE).isoformat(),
        "readout_launch_utc": readout.isoformat(),
        "readout_end_exclusive_utc": (readout + 2 * MINUTE).isoformat(),
        "symbols": list(SYMBOLS),
    }


def publisher_at(observed, cutoff):
    available = {name: values for name, (clock, values) in observed.items() if clock <= cutoff}
    return {
        "verified_attempts": list(available),
        "revolving_growth_disagrees": len(set(available.values())) > 1,
    }


def readout(publisher_folder, market_attempt, slot, clock):
    try:
        report = publisher.replay(publisher_folder, clock)
    except UNREADABLE as error:
        report = {"status": "invalid_archive", "reason": str(error)}
    observed = {
        name: (
            stamp(row["available_at_utc"]),
            tuple(Decimal(row["annualized_growth_percent"][key]) for key in ("current", "prior")),
        )
        for name, row in report.get("attempts", {}).items()
        if row["status"] == "verified"
    }
    try:
        market, evidence = windows.read_observation(market_attempt, slot, clock)
    except UNREADABLE as error:
        market, evidence = {"status": "invalid_archive", "reason": str(error)}, None
    timeline = []
    if evidence is not None:
        timeline = [
            {
                **snapshot,
                "g19_at_cutoff": publisher_at(observed, cutoff),
            }
            for cutoff, snapshot in windows.minute_coverage(slot, evidence)
        ]
    return {
        "scope": "c23_g19_and_iex_input_coverage_v1",
        "as_of_utc": clock.isoformat(),
        "window": slot,
        "g19": report,
        "market": market,
        "minute_boundary_reconstruction": timeline,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("plan", "preflight", "run-due", "status", "record", "run-readout-due")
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
        root = checked(archive / "late-session-iex")
        attempt = checked(root / "scheduled" / str(SESSION))
        if args.mode == "plan":
            report = slot
        elif args.mode == "preflight":
            parent = checked(root / "preflight")
            parent.mkdir(parents=True, exist_ok=True)
            folder = Path(mkdtemp(dir=parent))
            report = {
                **windows.capture(folder / "capture", slot, preflight=True),
                "archive": folder.name,
            }
        elif args.mode == "run-due":
            report = windows.run_due(attempt, slot, clock)
        elif args.mode == "run-readout-due" and not (
            stamp(slot["readout_launch_utc"]) <= clock < stamp(slot["readout_end_exclusive_utc"])
        ):
            report = {"status": "outside_readout_window"}
        else:
            if args.mode == "record" and clock < stamp(slot["capture_deadline_utc"]):
                parser.error("Record after the scheduled market capture deadline")
            report = readout(
                checked(archive / "scheduled" / str(SESSION)), attempt, slot, args.as_of or clock
            )
            if args.mode != "status":
                path = checked(root / "readouts" / f"{clock:%Y%m%dT%H%M%S%fZ}.json")
                publish_timed_report(path, report)
                if args.mode == "run-readout-due":
                    report = {
                        "status": "readout_recorded",
                        "archive": path.name,
                        "market_status": report["market"]["status"],
                        "minute_boundaries": len(report["minute_boundary_reconstruction"]),
                    }
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "subscription_acknowledged")
    except (*UNREADABLE, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
