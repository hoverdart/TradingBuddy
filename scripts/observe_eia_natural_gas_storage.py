"""Collect and verify local EIA natural gas storage receipts during the pilot release."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp

from audit_eia_crude_inventory import EASTERN
from audit_eia_natural_gas_storage import FILES, audit, fetch_receipts
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/eia-natural-gas-storage-observer-v1")
RELEASE = date(2026, 12, 10)
WEEK = date(2026, 12, 4)
CONTROL = (date(2026, 12, 3), date(2026, 11, 27))
MARK = datetime.combine(RELEASE, time(10, 30), EASTERN).astimezone(UTC)
MINUTE = timedelta(minutes=1)
SLOTS = {f"plus-{lag}m": MARK + lag * MINUTE for lag in (1, 6)}


def plan():
    return {
        "release_date_et": RELEASE.isoformat(),
        "week_ending": WEEK.isoformat(),
        "scheduled_release_at_utc": MARK.isoformat(),
        "slots": {
            name: {
                "launch_at_utc": start.isoformat(),
                "latest_launch_exclusive_utc": (start + MINUTE).isoformat(),
                "receipt_deadline_utc": (start + 2 * MINUTE).isoformat(),
            }
            for name, start in SLOTS.items()
        },
    }


def start_time(folder, start):
    path = checked(folder / "started.json")
    if not path.is_file():
        return None
    started = stamp(json.loads(path.read_bytes())["started_at_utc"])
    if not start <= started < start + MINUTE:
        raise ValueError("EIA natural gas attempt started outside its launch window")
    return started


def reconstruct(folder, started, deadline):
    records = {}
    last = started
    for source in FILES:
        raw = checked(folder / f"{source}.receipt.json").read_bytes()
        receipt = json.loads(raw)
        requested = stamp(receipt["requested_at_utc"])
        received = stamp(receipt["received_at_utc"])
        if not last <= requested <= received:
            raise ValueError("EIA natural gas responses are outside their request sequence")
        last = received
        records[source] = sha256(raw).hexdigest()

    metadata = {
        "started_at_utc": started.isoformat(),
        "last_source_received_at_utc": last.isoformat(),
        "receipt_sha256": records,
    }
    if last > deadline:
        return {**metadata, "status": "late_receipts"}
    try:
        report = audit(folder, RELEASE, WEEK, as_of=deadline)
        if report["publisher_label_at_utc"] != MARK.isoformat():
            raise ValueError("EIA natural gas release label changed from the pilot schedule")
    except (IndexError, KeyError, TypeError, ValueError) as error:
        return {**metadata, "status": "unverified_edition", "reason": str(error)}
    return {**metadata, **report}


def complete(folder, start, clock):
    started = start_time(folder, start)
    if started is None or started > clock:
        return
    if not all(checked(folder / f"{source}.receipt.json").is_file() for source in FILES):
        return
    report = reconstruct(folder, started, start + 2 * MINUTE)
    if stamp(report["last_source_received_at_utc"]) > clock:
        raise ValueError("EIA natural gas publication would precede its source receipt")
    publish_timed_report(folder / "observation.json", report)


def run_due(folder, clock):
    for name, start in SLOTS.items():
        if start <= clock < start + MINUTE:
            slot = checked(folder / name)
            slot.parent.mkdir(parents=True, exist_ok=True)
            try:
                slot.mkdir(mode=0o700)
            except FileExistsError:
                pass
            else:
                publish(slot / "started.json", {"started_at_utc": clock.isoformat()})
                fetch_receipts(slot)
            complete(slot, start, now_utc())
            return True
    return False


def replay(folder, cutoff):
    slots = {}
    for name, start in SLOTS.items():
        slot = checked(folder / name)
        deadline = start + 2 * MINUTE
        started = start_time(slot, start) if cutoff >= start else None
        published = (
            read_timed_report(slot / "observation.json", cutoff)
            if started is not None and started <= cutoff
            else None
        )
        if published is None:
            status = "pending" if cutoff <= deadline else "unobserved"
            if started is not None and started <= cutoff:
                status = "capture_in_progress" if cutoff <= deadline else "capture_unpublished"
            slots[name] = {"status": status}
            continue
        raw, available = published
        report = json.loads(raw)
        if report != reconstruct(slot, started, deadline):
            raise ValueError("EIA natural gas observation disagrees with its archived receipts")
        if not stamp(report["last_source_received_at_utc"]) <= available <= cutoff:
            raise ValueError("EIA natural gas publication clock disagrees with its source receipt")
        slots[name] = {
            **report,
            "archive_sha256": sha256(raw).hexdigest(),
            "available_at_utc": available.isoformat(),
            "published_by_receipt_deadline": available <= deadline,
        }
    verified = sorted(
        (row for row in slots.values() if row["status"] == "verified"),
        key=lambda row: stamp(row["available_at_utc"]),
    )
    return {
        **plan(),
        "as_of_utc": cutoff.isoformat(),
        "attempts": slots,
        "first_verified": verified[0] if verified else None,
        "first_verified_within_slot": next(
            (row for row in verified if row["published_by_receipt_deadline"]), None
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status", "recover"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    if args.as_of is not None and args.mode != "status":
        parser.error("--as-of applies to status only")
    try:
        archive = checked(_check(args.root, collection=True) / ARCHIVE)
        folder = checked(archive / "scheduled" / str(RELEASE))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            preflight = checked(archive / "preflight")
            preflight.mkdir(parents=True, exist_ok=True)
            attempt = Path(mkdtemp(dir=preflight))
            fetch_receipts(attempt)
            report = {**audit(attempt, *CONTROL), "mode": "preflight", "archive": attempt.name}
            publish_timed_report(attempt / "observation.json", report)
        elif args.mode == "run-due" and not run_due(folder, now_utc()):
            report = {"status": "outside_capture_window"}
        else:
            if args.mode == "recover":
                clock = now_utc()
                for name, start in SLOTS.items():
                    complete(folder / name, start, clock)
            report = replay(folder, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
    except (IndexError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
