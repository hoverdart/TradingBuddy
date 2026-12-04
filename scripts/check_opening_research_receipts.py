"""Check the scheduled opening research receipts without contacting market feeds."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import audit_opening_auction_timeline as auction
import compare_iex_opening_quotes as quote_history
import verify_alpaca_stream as opening_stream
from check_forward_coverage import DEFAULT_ROOT
from probe_alpaca_stream import FEED, MODEL_MINUTES, SYMBOLS, opening_archive, opening_bounds

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

SESSIONS = tuple(date(2026, 12, day) for day in (7, 8, 9, 10))
STATUS_ARCHIVE = Path("data/quarantine/opening-research-receipts")
STAMP = "%Y%m%dT%H%M%S%fZ"


def checked_path(path):
    if _check(path, collection=True) != path:
        raise ValueError("Opening research evidence path contains a symlink")
    return path


def scheduled(check, scheduled_at, checked_at):
    if checked_at < scheduled_at:
        result = {"status": "pending"}
    else:
        try:
            result = check()
        except auction.UNREADABLE as error:
            result = {"status": "unverified", "reason": str(error)}
    return {"scheduled_at_utc": scheduled_at.isoformat(), **result}


def opening_capture(root, session, checked_at):
    parent = checked_path(opening_archive(root, session, MODEL_MINUTES))
    visible = []
    for attempt in sorted(parent.glob(f"{FEED}-*")):
        state, manifest = opening_stream.opening_attempt_receipt(
            checked_path(attempt), session, checked_at
        )
        if state != "pending":
            visible.append((attempt, manifest))
    if not visible:
        return None, None, "capture_not_observed"
    if len(visible) != 1:
        raise ValueError("Several IEX opening attempts are visible for one session")
    attempt, manifest = visible[0]
    return attempt, manifest, "capture_unfinished" if manifest is None else None


def iex_opening(root, session, checked_at, opening, deadline):
    attempt, manifest, blocker = opening_capture(root, session, checked_at)
    if blocker:
        status = "incomplete" if attempt else "not_observed"
        return {"status": status, "reason": blocker}
    try:
        raw = opening_stream.safe_read(attempt / "verification.json")
    except FileNotFoundError:
        return {"status": "not_observed", "reason": "verification_not_observed"}
    verified = opening_stream.verify_attempt(
        attempt, session, opening, deadline, minutes=MODEL_MINUTES
    )
    if json.loads(raw) != verified or sha256(manifest).hexdigest() != verified["manifest_sha256"]:
        raise ValueError("Retained IEX verification disagrees with capture replay")
    bar_outcome, _ = opening_stream.cutoff_outcome(verified)
    quotes = verified.get("quote_observations", {"status": "not_observed"})
    result = {
        "status": quotes["status"],
        "bar_cutoff_outcome": bar_outcome,
        "capture_finished_at_utc": opening_stream.parse_utc(
            json.loads(manifest)["finished_at"]
        ).isoformat(),
        "manifest_sha256": verified["manifest_sha256"],
        "verification_sha256": sha256(raw).hexdigest(),
    }
    if quotes["status"] == "verified":
        result.update(
            quote_frames_sha256=quotes["frames_sha256"],
            expected_boundaries=MODEL_MINUTES,
            both_symbols_two_sided=quotes["both_symbols_two_sided"],
            both_symbols_two_sided_from_completed_minute=quotes[
                "both_symbols_two_sided_from_completed_minute"
            ],
        )
    elif reason := quotes.get("reason"):
        result["reason"] = reason
    return result


def iex_history(root, session, checked_at, opening, deadline, stream):
    if stream["status"] != "verified":
        return {"status": "incomplete", "reason": "opening_quote_verification_unavailable"}
    attempt, _, blocker = opening_capture(root, session, checked_at)
    if blocker:
        raise ValueError("IEX opening attempt changed during the receipt check")
    try:
        raw = opening_stream.safe_read(attempt / "quote-history-reconciliation.json")
    except FileNotFoundError:
        return {"status": "not_observed", "reason": "historical_reconciliation_not_observed"}
    retained = json.loads(raw)
    latest_page = max(
        max(
            opening_stream.parse_utc(stamp)
            for stamp in retained["historical_receipts"][symbol]["page_receipts_utc"]
        )
        for symbol in SYMBOLS
    )
    if latest_page > checked_at:
        return {"status": "not_observed", "reason": "historical_pages_after_check"}
    if retained["stream_verification_sha256"] != stream["verification_sha256"]:
        raise ValueError("IEX quote verification changed during the receipt check")
    replay = quote_history.compare(
        attempt, session, opening, deadline, MODEL_MINUTES, None, preflight=False
    )
    if replay != retained:
        raise ValueError("Retained IEX quote reconciliation disagrees with replay")
    counts = Counter(
        row["symbols"][symbol]["status"] for row in replay["cutoffs"] for symbol in SYMBOLS
    )
    return {
        "status": "verified",
        "reconciliation_sha256": sha256(raw).hexdigest(),
        "last_historical_page_received_at_utc": latest_page.isoformat(),
        "boundary_status_counts": dict(counts),
    }


def delayed_reference(root, session, checked_at):
    minutes = auction.stream.REFERENCE_MINUTES
    parent = checked_path(
        root / auction.ARCHIVE / f"reference-{minutes[-1]}m" / session.isoformat()
    )
    archives = []
    for path in parent.glob("*.json"):
        try:
            available = datetime.strptime(path.stem, STAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        if available <= checked_at and path.stem == available.strftime(STAMP):
            archives.append((available, path))
    if not archives:
        return {"status": "not_observed", "reason": "reference_audit_not_observed"}
    available, path = max(archives)
    raw = opening_stream.safe_read(path)
    retained = json.loads(raw)
    parse_utc = opening_stream.parse_utc
    audited_at = parse_utc(retained["as_of_utc"])
    if parse_utc(retained.pop("audit_available_at_utc")) != available or audited_at > available:
        raise ValueError("Retained delayed SIP audit has inconsistent receipt clocks")
    if auction.audit_reference_clocks(root, session, audited_at) != retained:
        raise ValueError("Retained delayed SIP audit disagrees with replay")
    checkpoints = {}
    for length in minutes:
        row = retained["checkpoints"][str(length)]
        checkpoint = {"status": row["status"]}
        if evidence := row.get("auction"):
            checkpoint["auction_status"] = evidence["status"]
        if row["status"] == "compared":
            checkpoint["symbols"] = {
                symbol: {
                    "auction_identity": evidence["auction_trade_identity"]["status"],
                    **evidence["trade_receipt_coverage"],
                }
                for symbol, evidence in row["symbols"].items()
            }
        checkpoints[str(length)] = checkpoint
    complete = all(
        row["status"] == "compared"
        and all(
            row["symbols"][symbol]["auction_identity"] == "matched"
            and not row["symbols"][symbol]["missing_minute_starts_utc"]
            for symbol in SYMBOLS
        )
        for row in checkpoints.values()
    )
    capture_status = retained["stream_capture"]["status"]
    if complete:
        status = "verified"
    elif capture_status == "unverified":
        status = "unverified"
    else:
        status = "incomplete"
    return {
        "status": status,
        "audit_available_at_utc": available.isoformat(),
        "audit_sha256": sha256(raw).hexdigest(),
        "capture_status": capture_status,
        "checkpoints": checkpoints,
    }


def session_status(root, session, checked_at):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    stream = scheduled(
        lambda: iex_opening(root, session, checked_at, opening, deadline),
        opening + timedelta(minutes=33),
        checked_at,
    )
    return {
        "session_date_et": session.isoformat(),
        "c1_delayed_sip_reference": scheduled(
            lambda: delayed_reference(root, session, checked_at),
            opening + timedelta(minutes=35),
            checked_at,
        ),
        "c2_iex_opening_quotes": stream,
        "c2_iex_historical_quotes": scheduled(
            lambda: iex_history(root, session, checked_at, opening, deadline, stream),
            opening + timedelta(minutes=59),
            checked_at,
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, choices=SESSIONS)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    checked_at = datetime.now(UTC)
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing opening research archive")
        sessions = (args.session,) if args.session else SESSIONS
        report = {
            "scope": "scheduled_opening_research_input_receipts",
            "checked_at_utc": checked_at.isoformat(),
            "sessions": [session_status(root, session, checked_at) for session in sessions],
        }
        if args.retain:
            available = datetime.now(UTC)
            if available < checked_at:
                raise ValueError("Local clock regressed during the opening research receipt check")
            report["available_at_utc"] = available.isoformat()
            destination = root / STATUS_ARCHIVE / f"{available:{STAMP}}.json"
            publish(checked_path(destination), report)
    except auction.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
