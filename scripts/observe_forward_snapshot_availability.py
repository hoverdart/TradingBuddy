"""Record when forward SIP snapshots have been verified on local disk."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path

import audit_forward_retrieval_cutoffs as retrieval
import audit_huber_active_quote_clock as active_quotes
import check_forward_health as health
from collect_huber_active import ARCHIVE as ACTIVE_ARCHIVE
from opening_receipt_publication import publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/forward-snapshot-availability-v1")
PILOT = {date(2026, 12, monday + offset) for monday in (7, 14) for offset in range(5)}
SLOTS = {
    "after_collection": (time(14, 45), time(14, 55)),
    "before_coverage": (time(15, 20), retrieval.COVERAGE_CHECK),
    "after_coverage": (time(15, 35), time(15, 45)),
    "after_recovery": (time(16, 35), time(16, 45)),
}
STAMP = "%Y%m%dT%H%M%S%fZ"
RECEIPT_SUFFIX = ".publication.json"
VERIFIED = {"by_scheduled_check", "after_scheduled_check"}


def due_slot(now):
    local = now.astimezone(retrieval.PACIFIC)
    if local.date() not in PILOT:
        return None
    return next((slot for slot, (start, end) in SLOTS.items() if start <= local.time() < end), None)


def scheduled_check(day):
    return datetime.combine(day, retrieval.COVERAGE_CHECK, retrieval.PACIFIC).astimezone(UTC)


def receipt_folder(root, day):
    return retrieval.checked(root / ARCHIVE / day.isoformat())


def receipt_name(slot, started):
    return f"manual-{started:{STAMP}}" if slot == "manual" else slot


def inspect(raw, name, day, available):
    record = json.loads(raw)
    started = stamp(record["check_started_at_utc"])
    scheduled = scheduled_check(day)
    slot = record["slot"]
    local = started.astimezone(retrieval.PACIFIC)
    due = health.due_sessions(started)
    session = due.loc[str(day) : str(day)]
    if (
        record["session_date_et"] != day.isoformat()
        or stamp(record["scheduled_coverage_check_at_utc"]) != scheduled
        or receipt_name(slot, started) != name
        or started > available
        or (slot != "manual" and (local.date() != day or due_slot(started) != slot))
        or session.empty
        or started < session.close.iloc[0] + timedelta(minutes=20)
    ):
        raise ValueError("Snapshot availability receipt has inconsistent scope or clocks")
    snapshots = record["snapshots"]
    if snapshots.keys() != {"bars", "calendar_quotes"} or snapshots["bars"].keys() != {
        "SPY",
        "XLF",
    }:
        raise ValueError("Snapshot availability receipt has an unexpected series")
    full = session.close.iloc[0] - session.open.iloc[0] == timedelta(minutes=390)
    expected_windows = health.WINDOWS.keys() if full else set()
    if snapshots["calendar_quotes"].keys() != expected_windows:
        raise ValueError("Snapshot availability receipt has an unexpected quote window")
    for items in snapshots.values():
        for evidence in items.values():
            if evidence["status"] in VERIFIED:
                terminal = health.archive_clock(evidence["terminal_page_received_at_utc"])
                if (
                    evidence["status"]
                    != retrieval.terminal_status(terminal, scheduled, started)["status"]
                    or len(bytes.fromhex(evidence["manifest_sha256"])) != 32
                ):
                    raise ValueError("Snapshot availability disagrees with its terminal receipt")
            elif (
                evidence["status"] not in {"missing", "unverified", "after_audit_clock"}
                or evidence["terminal_page_received_at_utc"] is not None
                or "manifest_sha256" in evidence
            ):
                raise ValueError("Unverified snapshot availability includes a terminal receipt")
    if {"active_tape_publication", "active_tape_integrity"} & record.keys():
        if not full or day == due.index[0].date():
            raise ValueError("No active tape is due for this snapshot observation")
    if "active_tape_publication" in record:
        check_active_publication(record["active_tape_publication"], scheduled, started)
    if "active_tape_integrity" in record:
        if slot != "manual":
            raise ValueError(
                "Independent active tape integrity checks require a manual observation"
            )
        check_active_integrity(record["active_tape_integrity"])
    return record


def check_active_publication(evidence, scheduled, started):
    status = evidence["status"]
    if status not in VERIFIED:
        if status not in {"unrecorded", "unverified", "after_audit_clock"} or (
            evidence.keys() - {"status", "reason"}
        ):
            raise ValueError("Unverified active tape includes publication evidence")
        return
    terminal = stamp(evidence["terminal_http_page_received_at_utc"])
    observed = stamp(evidence["archive_observed_at_utc"])
    if (
        not terminal <= observed <= started
        or status != ("by_scheduled_check" if observed <= scheduled else "after_scheduled_check")
        or evidence["observation"] not in {"collection", "recovery"}
        or not re.fullmatch(r"[0-9a-f]{32}", evidence["attempt"])
        or any(
            not re.fullmatch(r"[0-9a-f]{64}", evidence[key])
            for key in ("manifest_sha256", "tape_sha256", "publication_receipt_sha256")
        )
    ):
        raise ValueError("Active tape verification disagrees with its publication evidence")


def check_active_integrity(evidence):
    status = evidence["status"]
    if status == "invalid" and evidence.keys() == {"status", "reason"}:
        return
    if status in {"missing_manifest", "exceeds_limit"} and evidence.keys() == {"status"}:
        return
    hashes = {"manifest_sha256", "tape_sha256"}
    count = evidence.get("quote_count_before_expiry")
    if (
        status not in {"verified", "empty"}
        or evidence.keys() != hashes | {"status", "page_count", "quote_count_before_expiry"}
        or any(not re.fullmatch(r"[0-9a-f]{64}", evidence[key]) for key in hashes)
        or type(evidence["page_count"]) is not int
        or evidence["page_count"] <= 0
        or type(count) is not int
        or count < 0
        or (count > 0) != (status == "verified")
    ):
        raise ValueError("Invalid independent active tape integrity evidence")


def active_integrity_evidence(root, timing):
    try:
        folder = retrieval.checked(root / ACTIVE_ARCHIVE / str(timing.Index.date()))
        evidence = active_quotes.audit_session(folder, timing)
    except retrieval.UNREADABLE as error:
        return {"status": "invalid", "reason": str(error)}
    status = evidence["status"]
    if status not in {"verified", "empty"}:
        return {"status": status}
    return {
        "status": status,
        "manifest_sha256": evidence["manifest_sha256"],
        "tape_sha256": evidence["tape_sha256"],
        "page_count": evidence["page_count"],
        "quote_count_before_expiry": evidence["active_records"],
    }


def audit(root, day, as_of):
    scheduled = scheduled_check(day)
    folder = receipt_folder(root, day)
    attempts = {}
    versions = {"bars": {}, "calendar_quotes": {}}
    publications = []
    for marker in folder.glob(f"*{RECEIPT_SUFFIX}"):
        name = marker.name.removesuffix(RECEIPT_SUFFIX)
        publication = read_timed_report(folder / f"{name}.json", as_of)
        if publication is not None:
            raw, available = publication
            publications.append((available, name, raw))
    for available, name, raw in sorted(publications):
        record = inspect(raw, name, day, available)
        attempts[name] = {
            "available_at_utc": available.isoformat(),
            "observation_sha256": sha256(raw).hexdigest(),
            **record,
        }
        if "active_tape_publication" in record:
            active = record["active_tape_publication"]
            active_versions = versions.setdefault("active_tape", {})
            if active["status"] in VERIFIED:
                active_versions.setdefault(
                    active["publication_receipt_sha256"],
                    {
                        **active,
                        "first_verification_available_at_utc": available.isoformat(),
                        "verification_available_by_scheduled_check": available <= scheduled,
                        "verification_observation": name,
                    },
                )
        if "active_tape_integrity" in record:
            integrity = record["active_tape_integrity"]
            verified_tapes = versions.setdefault("active_tape_integrity", {})
            if integrity["status"] in {"verified", "empty"}:
                verified_tapes.setdefault(
                    integrity["manifest_sha256"],
                    {
                        **integrity,
                        "first_verification_available_at_utc": available.isoformat(),
                        "verification_available_by_scheduled_check": available <= scheduled,
                        "verification_observation": name,
                    },
                )
        for kind, items in record["snapshots"].items():
            for label, row in items.items():
                if row["status"] not in VERIFIED:
                    continue
                digest = row["manifest_sha256"]
                versions[kind].setdefault(label, {}).setdefault(
                    digest,
                    {
                        "first_verification_available_at_utc": available.isoformat(),
                        "verification_available_by_scheduled_check": available <= scheduled,
                        "terminal_page_received_at_utc": row["terminal_page_received_at_utc"],
                        "observation": name,
                    },
                )
    return {
        "scope": "local_forward_sip_snapshot_verification",
        "session_date_et": day.isoformat(),
        "scheduled_coverage_check_at_utc": scheduled.isoformat(),
        "verified_snapshot_versions": versions,
        "observations": attempts,
    }


def record(root, day, slot, started, *, verify_active_archive=False):
    due = health.due_sessions(started)
    session = due.loc[day.isoformat() : day.isoformat()]
    if session.empty:
        raise ValueError("The selected registered session is not due for collection")
    folder = receipt_folder(root, day)
    name = receipt_name(slot, started)
    path = retrieval.checked(folder / f"{name}.json")
    if read_timed_report(path, started) is None:
        if path.exists():
            result = json.loads(path.read_bytes())
        else:
            (timing,) = session.itertuples()
            scheduled = scheduled_check(day)
            result = {
                "session_date_et": day.isoformat(),
                "slot": slot,
                "check_started_at_utc": started.isoformat(),
                "scheduled_coverage_check_at_utc": scheduled.isoformat(),
                "snapshots": retrieval.session_snapshot_evidence(root, timing, scheduled, started),
            }
            if day != due.index[0].date() and timing.close - timing.open == timedelta(minutes=390):
                result["active_tape_publication"] = retrieval.active_publication_evidence(
                    root, timing, scheduled, started
                )
                if verify_active_archive:
                    result["active_tape_integrity"] = active_integrity_evidence(root, timing)
            elif verify_active_archive:
                raise ValueError("The selected session has no registered active tape")
        inspect(json.dumps(result), name, day, now_utc())
        publish_timed_report(path, result)
    return audit(root, day, now_utc())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "record", "status"))
    parser.add_argument("--root", type=Path, default=health.DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument(
        "--verify-active-archive",
        action="store_true",
        help="verify an archived XLF tape independently of its original receipt clocks",
    )
    args = parser.parse_args()
    now = now_utc()
    if args.mode == "run-due" and (args.session is not None or args.as_of is not None):
        parser.error("Scheduled observations use the current session and clock")
    if args.mode != "run-due" and args.session is None:
        parser.error("--session is required for a manual observation or status check")
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("Only status accepts a past --as-of clock")
    if args.verify_active_archive and args.mode != "record":
        parser.error("Only manual record accepts --verify-active-archive")
    try:
        root = _check(args.root, collection=True)
        if args.mode == "status":
            result = audit(root, args.session, args.as_of or now)
        elif args.mode == "record":
            result = record(
                root, args.session, "manual", now, verify_active_archive=args.verify_active_archive
            )
        elif slot := due_slot(now):
            result = record(root, now.astimezone(retrieval.PACIFIC).date(), slot, now)
        else:
            result = {"status": "outside_pilot_window"}
    except retrieval.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
