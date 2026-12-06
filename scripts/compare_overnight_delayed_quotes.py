"""Reconcile delayed quotes around the December rollout with the later SIP archive."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from time import monotonic, sleep

import audit_overnight_quote_rollout as rollout
import observe_overnight_delayed_quotes as delayed
from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import decode_archived_pages, market_rows
from opening_receipt_publication import publish_timed_report, read_timed_report
from quote_record_identity import compare_quote_records, quote_key

from buddycore.contracts import utc
from tradingbuddy.data.access import _check

POLL_SECONDS = 15
PUBLISHED_STATUSES = {"compared", "partially_compared"}


def compare(root, at, *, phase=delayed.PHASES[0]):
    at = utc(at)
    start, mark, end = delayed.marks(phase)
    receipt_end = end + delayed.DELAY
    deadline = receipt_end + delayed.CAPTURE_GRACE
    attempt = safe_path(delayed.capture_parent(root, phase) / "capture")
    historical_directory = safe_path(root / rollout.ARCHIVE / "launch")
    result = {
        "scope": "overnight_delayed_sip_and_historical_sip_quote_identity",
        "stream_feed": delayed.FEED,
        "historical_feed": "sip",
        "regular_session_date_et": delayed.SESSION.isoformat(),
        **({"phase": phase} if phase != delayed.PHASES[0] else {}),
    }
    if at < deadline:
        return {**result, "status": "pending", "reason": "capture_window_open"}
    manifest = safe_path(attempt / "manifest.json")
    if not manifest.is_file():
        return {**result, "status": "incomplete", "reason": "capture_manifest_missing"}
    published = delayed.read_published_capture(attempt, at, phase=phase)
    if published is None:
        return {**result, "status": "pending", "reason": "capture_not_yet_available"}
    capture, stream_rows, manifest_hash, available = published
    checkpoints = {"delayed_window_end": receipt_end, "capture_deadline": deadline}
    coverage = {label: capture["quote_checkpoints"][label]["status"] for label in checkpoints}
    if "observed" not in coverage.values():
        return {**result, "status": "incomplete", "reason": "capture_not_verified"}
    _, opening, closing = rollout.windows(delayed.SESSION)
    window = delayed.HISTORICAL_WINDOWS[phase]
    historical = rollout.inspect_window(
        historical_directory, window, "sip", mark, opening, closing, at, None
    )
    if historical["status"] != "verified_archive":
        return {**result, "status": "incomplete", "historical_status": historical["status"]}
    history_path = safe_path(historical_directory / f"{window}-sip.json")
    historical_raw = history_path.read_bytes()
    if sha256(historical_raw).hexdigest() != historical["receipt_sha256"]:
        raise ValueError("Historical SIP archive changed during verification")
    capture_pages = json.loads(historical_raw)
    receipts = rollout.page_receipts(capture_pages)
    if receipts[0] <= deadline or any(a > b for a, b in pairwise(receipts)) or receipts[-1] > at:
        raise ValueError("Historical quote pages are outside the reconciliation clock")
    pages = decode_archived_pages(
        capture_pages,
        history_path.name,
        "quotes",
        rollout.quote_request("sip", mark),
        parse_float=Decimal,
    )
    rows = market_rows(pages, "quotes", symbols=delayed.SYMBOLS)
    historical_counts = {
        symbol: Counter(
            quote_key(event, row) for event, row in rows[symbol] if start <= event < end
        )
        for symbol in delayed.SYMBOLS
    }
    result.update(
        status="compared" if capture["status"] == "verified_capture" else "partially_compared",
        overnight_event_date_et=capture["overnight_event_date_et"],
        stream_manifest_sha256=manifest_hash,
        stream_manifest_available_at_utc=available.isoformat(),
        stream_frames_sha256=capture["frames_sha256"],
        historical_receipt_sha256=historical["receipt_sha256"],
        historical_page_receipts_utc=[receipt.isoformat() for receipt in receipts],
    )
    if result["status"] == "partially_compared":
        result["stream_coverage_through_utc"] = capture["coverage_through_utc"]
    result["checkpoints"] = {}
    for label, cutoff in checkpoints.items():
        row = {"receipt_cutoff_utc": cutoff.isoformat()}
        if coverage[label] == "observed":
            row["symbols"] = {
                symbol: compare_quote_records(
                    Counter(
                        quote_key(event, record)
                        for received, event, record in stream_rows[symbol]
                        if received <= cutoff
                    ),
                    historical_counts[symbol],
                )
                for symbol in delayed.SYMBOLS
            }
        else:
            row.update(status="uncompared", stream_coverage=coverage[label])
        result["checkpoints"][label] = row
    return result


def compare_when_history_available(root, wait_seconds, *, phase=delayed.PHASES[0]):
    """Poll for ready inputs while retaining the original stream checkpoints."""
    deadline = monotonic() + wait_seconds
    while True:
        report = compare(root, datetime.now(UTC), phase=phase)
        remaining = deadline - monotonic()
        awaiting_input = report.get("historical_status") == "not_observed" or report.get(
            "reason"
        ) in {"capture_manifest_missing", "capture_not_yet_available"}
        if not awaiting_input or remaining <= 0:
            return report
        sleep(min(POLL_SECONDS, remaining))


def verify_retained(root, at, *, phase=delayed.PHASES[0]):
    path = safe_path(delayed.capture_parent(root, phase) / "comparison.json")
    published = read_timed_report(path, at)
    if published is None:
        return {
            "status": "not_observed",
            "phase": phase,
            "reason": "comparison_publication_not_observed",
        }
    raw, available = published
    retained = json.loads(raw)
    if (
        retained["status"] not in PUBLISHED_STATUSES
        or compare(root, available, phase=phase) != retained
    ):
        raise ValueError("Retained overnight quote comparison disagrees with replay at publication")
    return {
        "status": "verified",
        "phase": phase,
        "available_at_utc": available.isoformat(),
        "comparison_sha256": sha256(raw).hexdigest(),
        "comparison": retained,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--phase", choices=delayed.PHASES, default=delayed.PHASES[0])
    parser.add_argument("--verify", action="store_true", help="Replay a published comparison")
    parser.add_argument("--as-of", type=datetime.fromisoformat, help="Audit cutoff for --verify")
    parser.add_argument(
        "--wait-for-history",
        metavar="SECONDS",
        type=int,
        default=0,
        help="Wait for the overnight capture publication and historical SIP receipt",
    )
    args = parser.parse_args()
    if args.wait_for_history < 0:
        parser.error("--wait-for-history must be nonnegative")
    if (args.verify and args.wait_for_history) or (args.as_of is not None and not args.verify):
        parser.error("Verification accepts --as-of in place of --wait-for-history")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        if args.verify:
            now = datetime.now(UTC)
            checked_at = utc(args.as_of) if args.as_of is not None else now
            if checked_at > now:
                raise ValueError("Verification cutoff cannot be in the future")
            report = verify_retained(root, checked_at, phase=args.phase)
        else:
            report = compare_when_history_available(root, args.wait_for_history, phase=args.phase)
            if report["status"] in PUBLISHED_STATUSES:
                target = safe_path(delayed.capture_parent(root, args.phase) / "comparison.json")
                publish_timed_report(target, report)
    except INCOMPLETE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] in {"compared", "verified"} else 3


if __name__ == "__main__":
    raise SystemExit(main())
