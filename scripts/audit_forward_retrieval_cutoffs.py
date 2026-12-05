"""Audit forward HTTP page reception against the scheduled archive coverage check."""

import argparse
import json
import zlib
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import check_forward_health as health
import collect_huber_active_receipts as active_receipts

from tradingbuddy.data.access import _check
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/forward-retrieval-cutoffs-v2")
PUBLICATION_ARCHIVE = Path("data/quarantine/forward-retrieval-cutoffs-v3")
PACIFIC = ZoneInfo("America/Los_Angeles")
COVERAGE_CHECK = time(15, 30)
UNREADABLE = (EOFError, KeyError, OSError, TypeError, ValueError, zlib.error)


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("Unexpected symlink in forward retrieval evidence")
    return path


def terminal_status(received, scheduled, as_of):
    if received > as_of:
        return {"status": "after_audit_clock", "terminal_page_received_at_utc": None}
    return {
        "status": "by_scheduled_check" if received <= scheduled else "after_scheduled_check",
        "terminal_page_received_at_utc": received.isoformat(),
    }


def snapshot_evidence(path, verify, scheduled, as_of):
    manifest = checked(path / "manifest.json")
    raw = manifest.read_bytes()
    pages = json.loads(raw)["pages"]
    if not isinstance(pages, list) or not pages:
        raise ValueError("Snapshot manifest has no terminal page")
    declared_terminal = health.archive_clock(pages[-1]["retrieval_time_utc"])
    if declared_terminal > as_of:
        return terminal_status(declared_terminal, scheduled, as_of)
    terminal = verify()
    if terminal != declared_terminal or raw != manifest.read_bytes():
        raise ValueError(
            "Snapshot manifest or terminal page disagrees with the receipt-clock audit"
        )
    result = terminal_status(terminal, scheduled, as_of)
    result["manifest_sha256"] = sha256(raw).hexdigest()
    return result


def bar_evidence(root, day, symbol, timing, scheduled, as_of):
    health.archive_path(root, health.BAR_ARCHIVE / day / symbol)
    path, checksum = health.forward_bar_snapshot(root, day, symbol)
    params = bar_parameters(symbol, "sip", day, day)
    return snapshot_evidence(
        path,
        lambda: health.verify_forward_bar_snapshot(path, checksum, params, day, timing.close)[1],
        scheduled,
        as_of,
    )


def quote_evidence(archive, day, role, timing, scheduled, as_of):
    health.archive_path(archive, Path(day) / role)
    path = health.calendar_quote_snapshot(archive, day, role)
    params = health.calendar_quote_parameters(timing, role)
    return snapshot_evidence(
        path, lambda: health.verify_calendar_quote_snapshot(path, params, day), scheduled, as_of
    )


def read_coverage_receipt(path, day, due_count, due_at, as_of):
    raw = checked(path).read_bytes()
    receipt = json.loads(raw)
    finished = health.archive_clock(receipt["completed_at_utc"])
    if finished > as_of:
        return None
    cutoff = health.archive_clock(receipt["coverage_cutoff_at_utc"])
    initial = receipt["initial_archive_checks"]
    final = receipt["final_archive_checks"]
    if (
        receipt["scope"] != "forward_collection_coverage"
        or receipt["session_date_et"] != day
        or receipt["due_sessions"] != due_count
        or not due_at <= cutoff <= finished
        or any(
            not isinstance(checks, dict)
            or checks.keys() != set(health.COLLECTORS)
            or any(value is not None and type(value) is not bool for value in checks.values())
            for checks in (initial, final)
        )
    ):
        raise ValueError(f"Invalid retained forward health receipt for {day}")
    return (
        finished,
        path.name,
        {
            "completed_at_utc": finished.isoformat(),
            "coverage_cutoff_at_utc": cutoff.isoformat(),
            "initial_archive_checks": initial,
            "receipt_sha256": sha256(raw).hexdigest(),
        },
        final,
    )


def archive_health_evidence(folder, day, due_count, due_at, as_of):
    verified, errors = [], {}
    try:
        paths = sorted(path for path in checked(folder).iterdir() if path.suffix == ".json")
    except FileNotFoundError:
        paths = []
    except UNREADABLE as error:
        paths = []
        errors["receipt_directory"] = str(error)
    for path in paths:
        try:
            if row := read_coverage_receipt(path, day, due_count, due_at, as_of):
                verified.append(row)
        except UNREADABLE as error:
            errors[path.name] = str(error)
    ordered = sorted(verified)
    return {
        "first_retained_all_archives_verified": next(
            (evidence for _, _, evidence, final in ordered if all(final.values())), None
        ),
        "first_retained_check_by_collector": {
            job: next((evidence for _, _, evidence, final in ordered if final[job]), None)
            for job in health.COLLECTORS
        },
        "unverified_health_receipts": errors,
    }


def snapshot_status(read, *args):
    try:
        return read(*args)
    except FileNotFoundError as error:
        return {"status": "missing", "reason": str(error), "terminal_page_received_at_utc": None}
    except UNREADABLE as error:
        return {"status": "unverified", "reason": str(error), "terminal_page_received_at_utc": None}


def session_snapshot_evidence(root, timing, scheduled, as_of):
    day = timing.Index.date().isoformat()
    bars = {
        symbol: snapshot_status(bar_evidence, root, day, symbol, timing, scheduled, as_of)
        for symbol in ("XLF", "SPY")
    }
    quotes = {}
    if timing.close - timing.open == timedelta(minutes=390):
        quotes = {
            role: snapshot_status(
                quote_evidence, root / health.QUOTE_ARCHIVE, day, role, timing, scheduled, as_of
            )
            for role in health.WINDOWS
        }
    return {"bars": bars, "calendar_quotes": quotes}


def active_publication_evidence(root, timing, scheduled, as_of):
    try:
        result = active_receipts.publication_at(
            root, timing.Index.date(), health.active_request(timing), as_of
        )
    except UNREADABLE as error:
        return {"status": "unverified", "reason": str(error)}
    if result["status"] != "verified":
        return result
    observed = health.archive_clock(result["archive_observed_at_utc"])
    return {
        **result,
        "status": "by_scheduled_check" if observed <= scheduled else "after_scheduled_check",
    }


def audit(root, through, as_of, *, include_active_publication=False):
    due = health.due_sessions(as_of)
    if through not in due.index.date:
        raise ValueError("The ending date must be a due exchange session in the registered window")
    due = due.loc[: through.isoformat()]
    receipt_archive = root / health.RECEIPTS
    sessions = {}
    totals = {"bars": Counter(), "calendar_quotes": Counter()}
    active_totals = Counter()
    for count, timing in enumerate(due.itertuples(), start=1):
        day = timing.Index.date()
        scheduled = datetime.combine(day, COVERAGE_CHECK, PACIFIC).astimezone(UTC)
        if as_of < scheduled:
            raise ValueError("The audit clock precedes the ending session's scheduled check")
        date_text = day.isoformat()
        snapshots = session_snapshot_evidence(root, timing, scheduled, as_of)
        for kind, items in snapshots.items():
            totals[kind].update(row["status"] for row in items.values())
        sessions[date_text] = {
            "scheduled_coverage_check_at_utc": scheduled.isoformat(),
            **snapshots,
            **archive_health_evidence(
                receipt_archive / date_text,
                date_text,
                count,
                timing.close + timedelta(minutes=20),
                as_of,
            ),
        }
        if (
            include_active_publication
            and count > 1
            and timing.close - timing.open == timedelta(minutes=390)
        ):
            publication = active_publication_evidence(root, timing, scheduled, as_of)
            sessions[date_text]["active_tape_publication"] = publication
            active_totals[publication["status"]] += 1
    return {
        "scope": "forward_sip_terminal_http_receipts_and_retained_coverage_checks",
        "as_of_utc": as_of.isoformat(),
        "original_market_receipt_times": "unknown",
        "terminal_receipt_establishes_archive_publication": False,
        "all_snapshot_clocks_verified": all(
            status in {"by_scheduled_check", "after_scheduled_check"}
            for counts in totals.values()
            for status in counts
        ),
        "summary": {
            **{kind: dict(counts) for kind, counts in totals.items()},
            **(
                {"active_tape_publication": dict(active_totals)}
                if include_active_publication
                else {}
            ),
        },
        "sessions": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=health.DEFAULT_ROOT)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=health.archive_clock, required=True)
    parser.add_argument("--retain", action="store_true")
    parser.add_argument("--include-active-publication", action="store_true")
    args = parser.parse_args()
    try:
        if args.as_of > datetime.now(UTC):
            raise ValueError("The audit clock is in the future")
        root = _check(args.root, collection=True)
        report = audit(
            root,
            args.through,
            args.as_of,
            include_active_publication=args.include_active_publication,
        )
        if args.retain:
            filename = f"{args.through}-{args.as_of.isoformat().replace(':', '')}.json"
            archive = PUBLICATION_ARCHIVE if args.include_active_publication else ARCHIVE
            publish(checked(root / archive / filename), report)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    health_receipts_valid = not any(
        row["unverified_health_receipts"] for row in report["sessions"].values()
    )
    return 0 if report["all_snapshot_clocks_verified"] and health_receipts_valid else 3


if __name__ == "__main__":
    raise SystemExit(main())
