"""Reconcile same-feed records around the C3 late-checkpoint pilot."""

import argparse
import base64
import json
from collections import Counter
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import audit_c3_mark_receipts as marks
import observe_c3_late_iex_quotes as live
import pandas as pd
from audit_c3_quote_cadence import checkpoint_cadence, history_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from compare_iex_opening_quotes import compare_multiplicity, history_rows
from quote_record_identity import quote_key
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish


def classify_historical_records(history, stream, cutoff):
    historical = Counter(quote_key(event.value, row) for event, row in history)
    timely = Counter(quote_key(event.value, row) for event, row, at in stream if at <= cutoff)
    late = Counter(quote_key(event.value, row) for event, row, at in stream if at > cutoff)
    multiplicity = compare_multiplicity(timely + late, historical)
    matched_timely = historical & timely
    matched_late = (historical - matched_timely) & late
    return {
        "historical_records": historical.total(),
        "matched_stream_by_cutoff": matched_timely.total(),
        "matched_stream_after_cutoff": matched_late.total(),
        "unmatched_in_captured_stream": (historical - matched_timely - matched_late).total(),
        "stream_records_without_historical_match": (
            multiplicity["stream_only"]
            - multiplicity["extra_stream_copies_of_historical_identities"]
        ),
        "all_captured_stream_vs_history": multiplicity,
    }


def snapshot_record(root, session, cutoff, as_of):
    path = marks.late_path(root, session)
    evidence = marks.quote_mark(path, session, cutoff, as_of, "c3_late_mark")
    if evidence["status"] != "two_sided":
        return evidence, None
    raw = safe_read(path)
    if sha256(raw).hexdigest() != evidence["receipt_sha256"]:
        raise ValueError("C3 REST archive changed during reconciliation")
    body = base64.b64decode(json.loads(raw)["body"], validate=True)
    row = json.loads(body, parse_float=Decimal)["quotes"][marks.SYMBOL]
    return evidence, row


def match_snapshot(snapshot, evidence, stream, history, start, cutoff):
    event = timestamp(snapshot)
    if not start <= event < cutoff:
        return {"status": "event_outside_compared_minute"}
    key = quote_key(event.value, snapshot)
    response = pd.Timestamp(evidence["response_received_at_utc"])
    first = min(
        (at for stamp, row, at in stream if quote_key(stamp.value, row) == key),
        default=None,
    )
    historical_matches = sum(quote_key(stamp.value, row) == key for stamp, row in history)
    return {
        "status": "compared",
        "exact_historical_records": historical_matches,
        "first_exact_stream_receipt_utc": first.isoformat() if first is not None else None,
        "exact_stream_record_visible_at_rest_receipt": first is not None and first <= response,
        "exact_stream_record_visible_at_cutoff": first is not None and first <= cutoff,
    }


def historical_archive(root, session):
    archive = history_path(root, session.isoformat(), "late_window_start")
    if _check(archive, collection=True) != archive:
        raise ValueError("C3 historical quote path contains a symlink")
    return archive


def audit(root, session, checked_at):
    start, cutoff = live.bounds(session)
    day = session.isoformat()
    report = {
        "scope": "c3_iex_late_checkpoint_quote_reconciliation",
        "session_date_et": day,
        "feed": live.FEED,
        "symbol": marks.SYMBOL,
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "evidence_as_of_utc": checked_at.isoformat(),
    }
    deadline = cutoff + live.transport.GRACE
    if checked_at < deadline:
        return {**report, "status": "pending"}

    attempt = root / marks.ARCHIVE / day / "late-stream-v1"
    stream_report, stream = {"transport_status": "not_observed"}, []
    if _check(attempt, collection=True) != attempt:
        raise ValueError("C3 stream archive path contains a symlink")
    if (attempt / "manifest.json").exists():
        try:
            stream_report, stream = live.read_window(attempt, session, start, cutoff)
            if pd.Timestamp(stream_report["finished_at_utc"]) > checked_at:
                stream_report, stream = {"transport_status": "not_observed"}, []
        except marks.entry_quote.UNREADABLE as error:
            stream_report, stream = {"transport_status": "unverifiable", "reason": str(error)}, []
    try:
        snapshot, snapshot_row = snapshot_record(root, session, cutoff, checked_at)
    except marks.entry_quote.UNREADABLE as error:
        snapshot, snapshot_row = {"status": "unverifiable", "reason": str(error)}, None
    report.update(stream=stream_report, rest_snapshot=snapshot)

    archive = historical_archive(root, session)
    if not archive.exists():
        return {**report, "status": "historical_archive_unavailable"}
    result = history_rows(
        archive, marks.SYMBOL, start, cutoff, cutoff, None, available_by=checked_at
    )
    if result is None:
        return {**report, "status": "historical_archive_after_check"}
    history, source = result
    report["historical_event_clock"] = {**checkpoint_cadence(history, cutoff), "archive": source}
    if not history:
        return {**report, "status": "historical_window_empty"}
    if stream_report["transport_status"] != "verified":
        return {**report, "status": "stream_unavailable"}
    coverage = classify_historical_records(history, stream, cutoff)
    report["history_vs_stream"] = coverage
    if snapshot_row is None:
        return {**report, "status": "snapshot_unavailable"}
    comparison = match_snapshot(snapshot_row, snapshot, stream, history, start, cutoff)
    if comparison["status"] == "event_outside_compared_minute":
        status = "snapshot_outside_window"
    elif (
        coverage["unmatched_in_captured_stream"]
        or coverage["stream_records_without_historical_match"]
        or not comparison["exact_historical_records"]
        or comparison["first_exact_stream_receipt_utc"] is None
    ):
        status = "source_records_unmatched"
    else:
        status = "reconciled"
    return {**report, "status": status, "rest_snapshot_comparison": comparison}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fetch", action="store_true", help="Collect missing historical pages")
    mode.add_argument("--as-of", type=lambda value: timestamp({"t": value}))
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing receipt archive")
        if args.fetch:
            start, cutoff = live.bounds(args.session)
            archive = historical_archive(root, args.session)
            if not archive.exists() and cutoff + live.transport.GRACE <= pd.Timestamp.now(tz="UTC"):
                client = HistoricalClient(Credentials.from_environment())
                history_rows(archive, marks.SYMBOL, start, cutoff, cutoff, client)
        checked_at = args.as_of if args.as_of is not None else pd.Timestamp.now(tz="UTC")
        report = audit(root, args.session, checked_at)
        if args.retain:
            folder = historical_archive(root, args.session).parent
            stamp = f"{checked_at:%Y%m%dT%H%M%S.%f}{checked_at.nanosecond:03d}Z"
            path = folder / f"reconciliation-{stamp}.json"
            if _check(path, collection=True) != path:
                raise ValueError("C3 reconciliation report path contains a symlink")
            publish(path, report)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] in {"pending", "reconciled"} else 3


if __name__ == "__main__":
    raise SystemExit(main())
