"""Observe the December Census advance retail report and archive its public receipts."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp

from audit_marts_vintages import CURRENT_PAGE, CURRENT_PDF, EASTERN, parse_rolling_release
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response
from pypdf.errors import PyPdfError

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/census-marts-release-v1")
RELEASE = datetime(2026, 12, 16, 8, 30, tzinfo=EASTERN)
MONTH = date(2026, 11, 1)
CONTROL = (date(2026, 10, 1), datetime(2026, 11, 17, 8, 30, tzinfo=EASTERN))
MINUTE = timedelta(minutes=1)
SLOTS = {f"plus-{lag}m": RELEASE.astimezone(UTC) + lag * MINUTE for lag in (1, 6)}
SOURCES = {"sales-page": CURRENT_PAGE, "release-pdf": CURRENT_PDF}


def plan():
    return {
        "report_month": MONTH.strftime("%Y-%m"),
        "release_date_et": RELEASE.date().isoformat(),
        "scheduled_release_at_utc": RELEASE.astimezone(UTC).isoformat(),
        "slots": {
            name: {
                "launch_at_utc": start.isoformat(),
                "launch_end_exclusive_utc": (start + MINUTE).isoformat(),
                "deadline_utc": (start + 2 * MINUTE).isoformat(),
            }
            for name, start in SLOTS.items()
        },
    }


def receipt_path(folder, source):
    return checked(folder / f"{source}.receipt.json")


def capture(folder, started):
    publish(checked(folder / "started.json"), {"started_at_utc": started.isoformat()})
    for source, url in SOURCES.items():
        receipt = request(url, headers={"Cache-Control": "no-cache"})
        publish(receipt_path(folder, source), receipt)


def reconstruct(folder, month, release, started, deadline=None):
    responses = {}
    last = started
    bodies = []
    failures = {}
    for source, url in SOURCES.items():
        raw = receipt_path(folder, source).read_bytes()
        receipt = json.loads(raw)
        received = stamp(receipt["received_at_utc"])
        if not last <= stamp(receipt["requested_at_utc"]) <= received:
            raise ValueError("Census response is outside its request sequence")
        body, last = verify_response(receipt, url, received)
        responses[source] = sha256(raw).hexdigest()
        if not body or receipt["http_status"] != 200 or receipt["error"] is not None:
            failures[source] = receipt["error"] or f"HTTP {receipt['http_status']}"
        bodies.append(body)
    metadata = {
        "report_month": month.strftime("%Y-%m"),
        "scheduled_release_at_utc": release.astimezone(UTC).isoformat(),
        "started_at_utc": started.isoformat(),
        "last_source_received_at_utc": last.isoformat(),
        "receipt_sha256": responses,
    }
    if deadline is not None and last > deadline:
        return {**metadata, "status": "late_receipts"}
    if failures:
        return {**metadata, "status": "source_unavailable", "failures": failures}
    try:
        values = parse_rolling_release(*bodies, month, release)
    except (ArithmeticError, IndexError, KeyError, PyPdfError, TypeError, ValueError) as error:
        return {**metadata, "status": "unverified_edition", "reason": str(error)}
    return {**metadata, "status": "verified", **values}


def started_at(folder, start, cutoff):
    if cutoff < start:
        return None
    try:
        data = json.loads(checked(folder / "started.json").read_bytes())
    except FileNotFoundError:
        return None
    started = stamp(data["started_at_utc"])
    if not start <= started < start + MINUTE:
        raise ValueError("Census capture started outside its launch window")
    return started if started <= cutoff else None


def complete(folder, start, clock):
    started = started_at(folder, start, clock)
    if started is None or not all(receipt_path(folder, source).is_file() for source in SOURCES):
        return
    report = reconstruct(folder, MONTH, RELEASE, started, start + 2 * MINUTE)
    if stamp(report["last_source_received_at_utc"]) > clock:
        raise ValueError("Cannot publish a Census observation before its source receipts")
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
                capture(slot, clock)
            complete(slot, start, now_utc())
            return True
    return False


def replay(folder, cutoff):
    attempts = {}
    for name, start in SLOTS.items():
        slot = checked(folder / name)
        deadline = start + 2 * MINUTE
        started = started_at(slot, start, cutoff)
        published = read_timed_report(slot / "observation.json", cutoff) if started else None
        if published is None:
            status = "pending" if cutoff <= deadline else "unobserved"
            if started is not None:
                status = "capture_in_progress" if cutoff <= deadline else "capture_unpublished"
            attempts[name] = {"status": status}
            continue
        raw, available = published
        report = json.loads(raw)
        if report != reconstruct(slot, MONTH, RELEASE, started, deadline):
            raise ValueError("Census observation disagrees with its archived receipts")
        if stamp(report["last_source_received_at_utc"]) > available:
            raise ValueError("Census publication clock precedes its source receipts")
        attempts[name] = {
            **report,
            "observation_sha256": sha256(raw).hexdigest(),
            "available_at_utc": available.isoformat(),
            "published_by_deadline": available <= deadline,
        }
    return {**plan(), "as_of_utc": cutoff.isoformat(), "attempts": attempts}


def preflight(archive):
    root = checked(archive / "preflight")
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(dir=root))
    started = now_utc()
    capture(folder, started)
    report = reconstruct(folder, *CONTROL, started)
    publish_timed_report(folder / "observation.json", report)
    return {**report, "archive": folder.name}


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
        folder = checked(archive / "scheduled" / RELEASE.date().isoformat())
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = preflight(archive)
        elif args.mode == "run-due" and not run_due(folder, now_utc()):
            report = {"status": "outside_capture_window"}
        else:
            if args.mode == "recover":
                for name, start in SLOTS.items():
                    complete(folder / name, start, now_utc())
            report = replay(folder, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "verified")
    except (IndexError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
