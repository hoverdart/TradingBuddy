"""Observe the October Fed G.19 edition from the dated HTML and PDF endpoints."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp

from audit_g19_vintages import EASTERN, UNREADABLE, corroborate, dated_url, reference_month
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/fed-g19-release-v1")
RELEASE = datetime(2026, 12, 7, 15, tzinfo=EASTERN)
CONTROL = datetime(2026, 11, 6, 15, tzinfo=EASTERN)
MINUTE = timedelta(minutes=1)
SLOTS = {f"plus-{lag}m": RELEASE.astimezone(UTC) + lag * MINUTE for lag in (1, 6)}


def sources(release):
    url = dated_url(release)
    return {"dated-html": url, "dated-pdf": url + "g19.pdf"}


def plan():
    return {
        "report_month": f"{reference_month(RELEASE):%Y-%m}",
        "release_date_et": str(RELEASE.date()),
        "scheduled_at_utc": RELEASE.astimezone(UTC).isoformat(),
        "slots": {
            name: {
                "launch_at_utc": start.isoformat(),
                "launch_end_exclusive_utc": (start + MINUTE).isoformat(),
                "receipt_deadline_utc": (start + 2 * MINUTE).isoformat(),
            }
            for name, start in SLOTS.items()
        },
    }


def receipt_path(folder, name):
    return checked(folder / f"{name}.receipt.json")


def capture(folder, release, started):
    publish(checked(folder / "started.json"), {"started_at_utc": started.isoformat()})
    for name, url in sources(release).items():
        receipt = request(url, headers={"Cache-Control": "no-cache"})
        publish(receipt_path(folder, name), receipt)


def reconstruct(folder, release, start=None):
    started = stamp(json.loads(checked(folder / "started.json").read_bytes())["started_at_utc"])
    if start is not None and not start <= started < start + MINUTE:
        raise ValueError("G.19 capture started outside the scheduled launch window")
    last, bodies, hashes, failures = started, [], {}, {}
    for name, url in sources(release).items():
        raw = receipt_path(folder, name).read_bytes()
        receipt = json.loads(raw)
        received = stamp(receipt["received_at_utc"])
        if not last <= stamp(receipt["requested_at_utc"]) <= received:
            raise ValueError("G.19 receipt clock differs from the request order")
        body, last = verify_response(receipt, url, received)
        if not body or receipt["http_status"] != 200 or receipt["error"] is not None:
            failures[name] = receipt["error"] or f"HTTP {receipt['http_status']}"
        bodies.append(body)
        hashes[name] = sha256(raw).hexdigest()
    report = {
        "started_at_utc": started.isoformat(),
        "last_source_received_at_utc": last.isoformat(),
        "receipt_sha256": hashes,
    }
    if start is not None and last > start + 2 * MINUTE:
        return {**report, "status": "late_receipts"}
    if failures:
        return {**report, "status": "source_unavailable", "failures": failures}
    try:
        return {**report, **corroborate(*bodies, release), "status": "verified"}
    except UNREADABLE as error:
        return {**report, "status": "unverified_edition", "reason": str(error)}


def run_due(folder, clock):
    for name, start in SLOTS.items():
        if not start <= clock < start + MINUTE:
            continue
        slot = checked(folder / name)
        try:
            slot.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            return True
        capture(slot, RELEASE, clock)
        report = reconstruct(slot, RELEASE, start)
        publish_timed_report(slot / "observation.json", report)
        return True
    return False


def replay(folder, cutoff):
    attempts = {}
    for name, start in SLOTS.items():
        slot = checked(folder / name)
        publication = (
            read_timed_report(slot / "observation.json", cutoff) if start <= cutoff else None
        )
        if publication is None:
            status = "pending" if cutoff <= start + 2 * MINUTE else "unobserved"
            ledger = checked(slot / "started.json")
            if start <= cutoff and ledger.is_file():
                started = stamp(json.loads(ledger.read_bytes())["started_at_utc"])
                if started <= cutoff:
                    status = "capture_unpublished"
            attempts[name] = {"status": status}
            continue
        raw, available = publication
        report = json.loads(raw)
        if report != reconstruct(slot, RELEASE, start):
            raise ValueError("G.19 observation differs from its original receipts")
        if stamp(report["last_source_received_at_utc"]) > available:
            raise ValueError("G.19 observation publication precedes its source receipts")
        attempts[name] = {
            **report,
            "available_at_utc": available.isoformat(),
            "published_by_deadline": available <= start + 2 * MINUTE,
        }
    return {**plan(), "as_of_utc": cutoff.isoformat(), "attempts": attempts}


def preflight(archive):
    parent = checked(archive / "preflight")
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(dir=parent))
    capture(folder, CONTROL, now_utc())
    report = reconstruct(folder, CONTROL)
    publish_timed_report(folder / "observation.json", report)
    return {**report, "archive": folder.name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("Only status accepts a past --as-of clock")
    try:
        archive = checked(_check(args.root, collection=True) / ARCHIVE)
        folder = checked(archive / "scheduled" / str(RELEASE.date()))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = preflight(archive)
        elif args.mode == "run-due" and not run_due(folder, now):
            report = {"status": "outside_capture_window"}
        else:
            report = replay(folder, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "verified")
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
