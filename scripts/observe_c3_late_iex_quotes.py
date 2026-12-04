"""Capture the original IEX quote receipt times before the C3 late checkpoint."""

import argparse
import asyncio
import json
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import observe_employment_iex_quotes as transport
import pandas as pd
from audit_c3_mark_receipts import ARCHIVE, HALF_HOUR, MINUTE, SYMBOL, market_sessions
from audit_c3_quote_cadence import checkpoint_cadence
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from probe_alpaca_stream import FEED, URL, decode_message
from verify_alpaca_stream import parse_utc, safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.research.registration import publish

SYMBOLS = transport.SYMBOLS


def bounds(session):
    _, market = market_sessions(session)
    if market.close - market.open != timedelta(hours=6, minutes=30):
        raise ValueError("The C3 stream requires a regular-length session")
    cutoff = market.close - HALF_HOUR
    return cutoff - MINUTE, cutoff


def verify(attempt, session, start, cutoff):
    report, _ = read_window(attempt, session, start, cutoff)
    return report


def read_window(attempt, session, start, cutoff):
    raw = safe_read(attempt / "frames.jsonl")
    manifest = json.loads(safe_read(attempt / "manifest.json"))
    digest = sha256(raw).hexdigest()
    if (
        manifest["endpoint"] != URL
        or manifest["feed"] != FEED
        or manifest["requested_quotes"] != list(SYMBOLS)
        or manifest.get("requested_statuses")
        or manifest["session_date_et"] != session.isoformat()
        or manifest["mode"] != "capture"
        or manifest["frames_sha256"] != digest
        or parse_utc(manifest["window_start_at"]) != start
        or parse_utc(manifest["window_end_at"]) != cutoff
        or not manifest["websockets_version"]
        or (raw and not raw.endswith(b"\n"))
    ):
        raise ValueError("C3 stream provenance disagrees")
    started = parse_utc(manifest["started_at"])
    finished = parse_utc(manifest["finished_at"])
    if not start - transport.START_LEAD <= started < start or finished < started:
        raise ValueError("C3 stream timestamps disagree")

    report = {
        "scope": "c3_late_checkpoint_iex_quote_receipts",
        "feed": FEED,
        "symbol": SYMBOL,
        "session_date_et": session.isoformat(),
        "start_utc": start.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "finished_at_utc": finished.isoformat(),
        "frames_sha256": digest,
        "interruption": manifest["interruption"],
    }
    frames = list(transport.parse_inbound(raw, started, finished))
    if len(frames) != manifest["frame_count"]:
        raise ValueError("C3 stream frame count disagrees")
    if report["interruption"] is not None:
        return {**report, "transport_status": "incomplete"}, []
    if len(frames) < 3:
        raise ValueError("Incomplete IEX handshake without a recorded interruption")
    subscribed, _ = transport.replay_subscription(frames)
    deadline = cutoff + transport.GRACE
    if subscribed > start or finished < deadline:
        return {**report, "transport_status": "incomplete", "reason": "window_not_covered"}, []

    observed = []
    clock_conflicts = 0
    for received, message in frames[3:]:
        for row in decode_message(message, parse_float=Decimal):
            if row["T"] != "q" or row["S"] not in SYMBOLS:
                raise ValueError("Unexpected frame after the C3 quote subscription")
            if row["S"] != SYMBOL or received > deadline:
                continue
            event = timestamp(row)
            if not start <= event < cutoff:
                continue
            if event > received:
                clock_conflicts += 1
            else:
                observed.append((event, row, received))
    observed.sort(key=lambda item: item[0])
    visible = [(event, row, received) for event, row, received in observed if received <= cutoff]
    visible_cadence = checkpoint_cadence([(event, row) for event, row, _ in visible], cutoff)
    if visible:
        latest_event = visible[-1][0]
        received = min(received for event, _, received in visible if event == latest_event)
        visible_cadence["first_receipt_of_latest_event_at_utc"] = received.isoformat()
    report = {
        **report,
        "transport_status": "verified",
        "subscribed_at_utc": subscribed.isoformat(),
        "frame_count": len(frames),
        "received_by_cutoff": visible_cadence,
        "in_window_records_received_after_cutoff": len(observed) - len(visible),
        "in_window_event_after_receipt_conflicts": clock_conflicts,
    }
    return report, observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "verify"))
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        start, cutoff = bounds(args.session)
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing receipt archive")
        path = root / ARCHIVE / args.session.isoformat() / "late-stream-v1"
        if _check(path, collection=True) != path:
            raise ValueError("Stream archive path contains a symlink")
        if args.mode == "capture":
            asyncio.run(
                transport.capture_quote_window(
                    path, Credentials.from_environment(), args.session, start, cutoff
                )
            )
        report = verify(path, args.session, pd.Timestamp(start), pd.Timestamp(cutoff))
        if args.retain:
            receipt = path / "verification.json"
            if _check(receipt, collection=True) != receipt:
                raise ValueError("Stream verification receipt path contains a symlink")
            publish(receipt, report)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return 0 if report["transport_status"] == "verified" else 3


if __name__ == "__main__":
    raise SystemExit(main())
