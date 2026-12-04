"""Replay the December 11 entry quote window from the scheduled opening stream."""

import base64
import json
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256

import observe_employment_entry_quotes as entry
import pandas as pd
from check_sector_data_pilot import timestamp
from compare_iex_opening_quotes import stream_rows
from probe_alpaca_stream import MINUTE, QUOTE_FRAMES_FILE, RESEARCH_MINUTES, opening_bounds
from quote_record_identity import quote_key
from quote_second_spreads import received_second_spreads
from verify_alpaca_stream import opening_capture, safe_read, verify_attempt

GRACE = timedelta(seconds=10)


def compare_rest(row, receipts, mark, response):
    event = timestamp(row)
    if not mark - MINUTE <= event < mark:
        return {"status": "event_outside_preceding_minute"}
    key = quote_key(event.value, row)
    first = min(
        (at for stamp, quote, at in receipts if quote_key(stamp.value, quote) == key),
        default=None,
    )
    return {
        "status": "compared",
        "first_exact_stream_receipt_utc": first.isoformat() if first is not None else None,
        "exact_stream_record_visible_at_rest_receipt": first is not None and first <= response,
        "exact_stream_record_visible_at_cutoff": first is not None and first <= mark,
    }


def quote_window(raw, mark, recorded_through, rest, response):
    rows = {symbol: {"before": [], "after": []} for symbol in entry.SYMBOLS}
    start, end = mark - MINUTE, mark + MINUTE
    records = stream_rows(raw, start, end, received_through=recorded_through)
    for symbol, event, quote, received in records:
        side = "before" if event < mark else "after"
        rows[symbol][side].append((event, quote, received))
    return {
        symbol: {
            "before": received_second_spreads(sides["before"], start, entry.FEED),
            "after": received_second_spreads(sides["after"], mark, entry.FEED),
            "rest_record_match": compare_rest(rest[symbol], sides["before"], mark, response)
            if rest is not None
            else {"status": "snapshot_unavailable"},
        }
        for symbol, sides in rows.items()
    }


def read_window(root, session, mark, at, receipt):
    minutes = RESEARCH_MINUTES
    opening, deadline = opening_bounds(session, minutes=minutes)
    recorded_through = pd.Timestamp(mark + MINUTE + GRACE)
    if not opening <= mark - MINUTE <= recorded_through <= deadline:
        raise ValueError("The scheduled opening stream does not cover the entry quote window")
    if at < deadline:
        return {"status": "pending", "capture_due_at_utc": deadline.isoformat()}

    attempt, manifest, blocker = opening_capture(root, session, at, minutes)
    if blocker:
        return {"status": "incomplete" if attempt else "not_observed", "reason": blocker}
    verified = verify_attempt(attempt, session, opening, deadline, minutes=minutes)
    if sha256(manifest).hexdigest() != verified["manifest_sha256"]:
        raise ValueError("Opening stream manifest changed during entry quote replay")
    quote_report = verified["quote_observations"]
    evidence = {
        "manifest_sha256": verified["manifest_sha256"],
        "capture_finished_at_utc": json.loads(manifest)["finished_at"],
        "receipts_through_utc": recorded_through.isoformat(),
    }
    if quote_report["status"] != "verified":
        reason = quote_report.get("reason", quote_report["status"])
        return {**evidence, "status": "unverified", "reason": reason}
    raw = safe_read(attempt / QUOTE_FRAMES_FILE)
    digest = sha256(raw).hexdigest()
    if digest != quote_report["frames_sha256"]:
        raise ValueError("Opening quote archive changed during entry quote replay")

    rest, response = None, None
    if receipt["status"] == "verified":
        path = root / entry.ARCHIVE / session.isoformat() / "capture.json"
        archived = safe_read(path)
        report = receipt["report"]
        if sha256(archived).hexdigest() != report["receipt_sha256"]:
            raise ValueError("Entry REST archive changed during stream comparison")
        body = base64.b64decode(json.loads(archived)["body"], validate=True)
        rest = json.loads(body, parse_float=Decimal)["quotes"]
        response = pd.Timestamp(report["response_received_at_utc"])
        evidence["rest_receipt_sha256"] = report["receipt_sha256"]

    return {
        **evidence,
        "status": "verified",
        "quote_frames_sha256": digest,
        "symbols": quote_window(raw, pd.Timestamp(mark), recorded_through, rest, response),
    }
