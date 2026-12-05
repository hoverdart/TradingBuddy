"""Retain pre-release weather and storage context for the December 10 gas pilot."""

import argparse
import json
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from shutil import copyfile

import audit_eia_gas_seasonal_context as context
import observe_eia_natural_gas_storage as gas
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/eia-gas-seasonal-context-observer-v1")
SLOTS = {
    name: datetime.combine(
        gas.RELEASE - timedelta(days=offset), time(13, 20), gas.EASTERN
    ).astimezone(UTC)
    for name, offset in (("primary", 2), ("backup", 1))
}
LAUNCH_WINDOW = timedelta(minutes=10)
OBSERVED_LABEL = f"noaa-observed-{gas.WEEK.year}"
UNREADABLE = (ImportError, IndexError, KeyError, OSError, TypeError, ValueError)


def plan():
    return {
        "release_date_et": gas.RELEASE.isoformat(),
        "release_cutoff_utc": gas.MARK.isoformat(),
        "week_ending": gas.WEEK.isoformat(),
        "slots": {name: start.isoformat() for name, start in SLOTS.items()},
    }


def started_at(folder, name):
    started = stamp(json.loads(checked(folder / "started.json").read_bytes())["started_at_utc"])
    start = SLOTS[name]
    if not start <= started < start + LAUNCH_WINDOW:
        raise ValueError("The seasonal context observation started outside its launch window")
    return started


def reconstruct(folder, name, cutoff):
    started = started_at(folder, name)
    raw = checked(folder / f"{OBSERVED_LABEL}.json").read_bytes()
    requested = stamp(json.loads(raw)["requested_at_utc"])
    result = context.audit(folder, gas.WEEK, cutoff)
    weather = result["gas_weighted_heating_weather"]
    clocks = [
        stamp(source["received_at_utc"])
        for source in (result["storage_normal"]["source"], *weather["sources"].values())
    ]
    observed = stamp(weather["sources"][str(gas.WEEK.year)]["received_at_utc"])
    if not started <= requested <= observed or max(clocks) > cutoff:
        raise ValueError("Seasonal context receipts disagree with the capture or publication clock")
    return {"slot": name, "started_at_utc": started.isoformat(), **result}


def slot_status(folder, name, cutoff):
    published = read_timed_report(folder / "context.json", cutoff)
    if published is None:
        return {"status": "pending" if cutoff < SLOTS[name] + LAUNCH_WINDOW else "unpublished"}
    raw, available = published
    result = json.loads(raw)
    if result != reconstruct(folder, name, available):
        raise ValueError("Saved seasonal context disagrees with its source receipts")
    complete = (
        result["storage_normal"]["status"] == "verified"
        and result["gas_weighted_heating_weather"]["status"] == "verified"
    )
    return {
        **result,
        "status": "complete" if complete else "incomplete",
        "available_at_utc": available.isoformat(),
        "available_before_release": available < gas.MARK,
    }


def replay(folder, cutoff):
    reports = {}
    for name in SLOTS:
        try:
            reports[name] = slot_status(folder / name, name, cutoff)
        except UNREADABLE as error:
            reports[name] = {"status": "invalid_archive", "reason": str(error)}
    complete = [
        row
        for row in reports.values()
        if row["status"] == "complete" and row["available_before_release"]
    ]
    first = min(complete, key=lambda row: stamp(row["available_at_utc"]), default=None)
    if (
        first
        and first["slot"] == "primary"
        and reports["backup"]["status"] in ("pending", "unpublished")
    ):
        reports["backup"] = {"status": "not_needed"}
    return {**plan(), "attempts": reports, "first_complete_before_release": first}


def run_due(folder, reference, clock):
    for name, start in SLOTS.items():
        if not start <= clock < start + LAUNCH_WINDOW:
            continue
        if name == "backup" and replay(folder, clock)["first_complete_before_release"]:
            return {"status": "backup_not_needed"}
        slot = checked(folder / name)
        slot.parent.mkdir(parents=True, exist_ok=True)
        try:
            slot.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            publish(slot / "started.json", {"started_at_utc": clock.isoformat()})
            for label in (context.WORKBOOK_LABEL, context.NORMAL_LABEL):
                file = f"{label}.json"
                copyfile(checked(reference / file), checked(slot / file))
            context.capture(slot, context.source_urls(context.weekdays(gas.WEEK)))
        if (
            all(
                checked(slot / f"{label}.json").is_file()
                for label in (context.WORKBOOK_LABEL, context.NORMAL_LABEL, OBSERVED_LABEL)
            )
            and checked(slot / "started.json").is_file()
        ):
            publish_timed_report(slot / "context.json", reconstruct(slot, name, now_utc()))
        return replay(folder, now_utc())
    return {"status": "outside_capture_window"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--reference-archive", type=Path)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    if (args.reference_archive is not None) != (args.mode in ("preflight", "run-due")):
        parser.error("--reference-archive is required only for preflight or run-due")
    if args.as_of and args.mode != "status":
        parser.error("--as-of applies to status only")
    try:
        folder = checked(_check(args.root, collection=True) / ARCHIVE / str(gas.RELEASE))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = context.audit(_check(args.reference_archive, collection=True), gas.CONTROL[1])
        elif args.mode == "run-due":
            report = run_due(folder, _check(args.reference_archive, collection=True), now_utc())
        else:
            report = replay(folder, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
