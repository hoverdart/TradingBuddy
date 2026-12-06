"""Retain paired HTTP release receipts and replay their publication clock."""

import json
from datetime import UTC, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp

from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import stamp, verify_response

from tradingbuddy.research.registration import publish

MINUTE = timedelta(minutes=1)


def release_slots(release):
    return {f"plus-{lag}m": release.astimezone(UTC) + lag * MINUTE for lag in (1, 6)}


def slot_plan(slots):
    return {
        name: {
            "launch_at_utc": start.isoformat(),
            "launch_end_exclusive_utc": (start + MINUTE).isoformat(),
            "receipt_deadline_utc": (start + 2 * MINUTE).isoformat(),
        }
        for name, start in slots.items()
    }


def receipt_path(folder, name):
    return checked(folder / f"{name}.receipt.json")


def capture(folder, sources, started, request):
    publish(checked(folder / "started.json"), {"started_at_utc": started.isoformat()})
    for name, url in sources.items():
        receipt = request(url, headers={"Cache-Control": "no-cache"})
        publish(receipt_path(folder, name), receipt)


def reconstruct(folder, sources, corroborate, unreadable, start=None):
    started = stamp(json.loads(checked(folder / "started.json").read_bytes())["started_at_utc"])
    if start is not None and not start <= started < start + MINUTE:
        raise ValueError("Publisher capture started outside the scheduled launch window")
    last, bodies, hashes, failures = started, [], {}, {}
    for name, url in sources.items():
        raw = receipt_path(folder, name).read_bytes()
        receipt = json.loads(raw)
        received = stamp(receipt["received_at_utc"])
        if not last <= stamp(receipt["requested_at_utc"]) <= received:
            raise ValueError("Publisher receipt clock differs from the request order")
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
        return {**report, **corroborate(*bodies), "status": "verified"}
    except unreadable as error:
        return {**report, "status": "unverified_edition", "reason": str(error)}


def run_due(folder, clock, slots, capture, reconstruct):
    for name, start in slots.items():
        if not start <= clock < start + MINUTE:
            continue
        slot = checked(folder / name)
        try:
            slot.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            return True
        capture(slot, clock)
        report = reconstruct(slot, start)
        publish_timed_report(slot / "observation.json", report)
        return True
    return False


def replay(folder, cutoff, slots, reconstruct):
    attempts = {}
    for name, start in slots.items():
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
        if report != reconstruct(slot, start):
            raise ValueError("Publisher observation differs from its original receipts")
        if stamp(report["last_source_received_at_utc"]) > available:
            raise ValueError("Publisher observation publication precedes its source receipts")
        attempts[name] = {
            **report,
            "available_at_utc": available.isoformat(),
            "published_by_deadline": available <= start + 2 * MINUTE,
        }
    return attempts


def preflight(archive, clock, capture, reconstruct):
    parent = checked(archive / "preflight")
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(dir=parent))
    capture(folder, clock)
    report = reconstruct(folder)
    publish_timed_report(folder / "observation.json", report)
    return {**report, "archive": folder.name}
