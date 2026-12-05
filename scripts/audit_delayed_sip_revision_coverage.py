"""Compare post-close revision coverage on CTA files and the delayed SIP stream."""

import argparse
import json
import re
from collections import Counter
from datetime import date
from hashlib import sha256
from pathlib import Path

import audit_cta_trade_revisions as cta
import pandas as pd
import probe_delayed_sip_close_revisions as capture
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.alpaca_trade_window import NEW_YORK
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/delayed-sip-post-close-revision-coverage-v1")
CTA_CLOCK = re.compile(r"_(\d{2}:\d{2}:\d{2})(?:\.(\d{0,9}))?")
REVISIONS = ("cancel", "correction", "error")


def reported_time(session, encoded):
    match = CTA_CLOCK.fullmatch(encoded)
    if match is None:
        raise ValueError("Unexpected CTA reported transmission clock")
    clock, fraction = match.groups()
    # Interpret the CXE time-of-day label, never the file's retrieval clock.
    clock = f"{clock}.{fraction}" if fraction else clock
    return pd.Timestamp(f"{session}T{clock}", tz=NEW_YORK).tz_convert("UTC")


def reference_counts(rows, session, start, end):
    counts = Counter()
    for row in rows:
        event = reported_time(session, row["reported_transmission_time"])
        if start <= event < end:
            counts[row["revision"]] += 1
    return {kind: counts[kind] for kind in REVISIONS}


def compare(rows, stream_report):
    stream_counts = {symbol: Counter() for symbol in capture.stream.SYMBOLS}
    for revision in stream_report["revision_receipts"]:
        if revision["received_in_declared_window"]:
            stream_counts[revision["symbol"]][revision["revision"]] += 1
    symbols = {}
    for symbol in capture.stream.SYMBOLS:
        expected = rows[symbol]
        observed = {kind: stream_counts[symbol][kind] for kind in REVISIONS}
        prints = stream_report["counts_by_symbol"][symbol].get(
            "trades_in_window_by_delayed_cutoff", 0
        )
        symbols[symbol] = {
            "cta_revision_rows_by_type": expected,
            "stream_revision_messages_by_type": observed,
            "stream_trades_in_window_by_cutoff": prints,
            "cta_types_with_no_stream_receipt": [
                kind for kind in REVISIONS if expected[kind] and not observed[kind]
            ],
            "stream_types_with_no_cta_row": [
                kind for kind in REVISIONS if observed[kind] and not expected[kind]
            ],
        }
    return symbols


def audit(root, session, as_of):
    start, end = capture.bounds(session)
    delay = capture.stream.DELAY
    cutoff = end + delay
    deadline = cutoff + capture.stream.CAPTURE_GRACE
    cxe = cta.audit(root, session, as_of)
    rows = (
        {
            symbol: reference_counts(cxe["symbols"][symbol], session, start, end)
            for symbol in capture.stream.SYMBOLS
        }
        if cxe["status"] == "verified"
        else None
    )
    stream_attempts = []
    path = checked_path(root / capture.ARCHIVE / str(session))
    for manifest in sorted(path.glob("*/manifest.json")):
        evidence = capture.verify(checked_path(manifest.parent), as_of=as_of)
        if evidence["session_date_et"] != str(session):
            raise ValueError("Delayed SIP attempt belongs to a different session")
        if evidence["status"] == "pending":
            continue
        attempt = {
            key: evidence[key]
            for key in (
                "status",
                "manifest_sha256",
                "frames_sha256",
                "capture_finished_at_utc",
                "acknowledged_channels",
            )
        }
        if evidence["status"] == "verified_transport" and rows is not None:
            attempt["comparison"] = compare(rows, evidence)
        stream_attempts.append(attempt)
    covered = any("comparison" in attempt for attempt in stream_attempts)
    return {
        "scope": "post_close_cta_and_delayed_sip_revision_coverage",
        "status": "verified_comparison" if covered else "comparison_unavailable",
        "session_date_et": str(session),
        "cta_reference_start_utc": start.isoformat(),
        "cta_reference_end_exclusive_utc": end.isoformat(),
        "stream_receipt_start_utc": (start + delay).isoformat(),
        "stream_receipt_cutoff_inclusive_utc": cutoff.isoformat(),
        "stream_capture_deadline_elapsed": as_of >= deadline,
        "cta": {
            "status": cxe["status"],
            "archive_received_at_utc": cxe.get("archive_received_at_utc"),
            "receipt_sha256": cxe.get("receipt_sha256"),
            "revision_rows_by_symbol_and_type": rows,
        },
        "stream_attempts": stream_attempts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--fetch-cta", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        if args.fetch_cta:
            cta.capture(root, args.session)
        as_of = args.as_of or now_utc()
        report = audit(root, args.session, as_of)
        if args.retain and report["status"] == "verified_comparison":
            digest = sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
            path = checked_path(root / ARCHIVE / str(args.session) / f"{digest}.json")
            publish(path, report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
