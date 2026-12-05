"""Rebuild delayed SIP candles from the minute receipts visible at each cutoff."""

import argparse
import json
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import probe_delayed_sip_trades as probe
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import publish_timed_report
from probe_alpaca_stream import decode_message

from buddycore.contracts import MarketObservation
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.features import FIVE_MINUTES
from tradingbuddy.research.candle_receipts import EASTERN, assemble_five_minute_receipt


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("Delayed SIP replay path contains a symlink")
    return path


def minute_observations(frames, session, start, end, subscribed, deadline):
    previous = subscribed
    for line in frames.splitlines():
        frame = json.loads(line)
        received = probe.parse_utc(frame["received_at"])
        if not previous <= received <= deadline:
            raise ValueError(
                "Delayed SIP bar frames are out of receipt order or outside the capture"
            )
        previous = received
        raw = frame["raw"]
        digest = sha256(raw.encode()).hexdigest()
        for row in decode_message(raw, parse_float=Decimal):
            if row["T"] != "b":
                continue
            symbol = row["S"]
            if symbol not in probe.SYMBOLS:
                raise ValueError("Unexpected symbol in delayed SIP bar frame")
            bar = probe.parse_minute_bar(row, probe.utc_timestamp(row["t"]), received, start, end)
            if bar is not None:
                yield MarketObservation(
                    event_time=bar.start,
                    available_at=received,
                    session_date=session,
                    instrument_id=symbol,
                    symbol=symbol,
                    feed=probe.FEED,
                    exchange_timestamp=bar.start,
                    received_time=received,
                    retrieval_time=received,
                    availability_basis="observed_receipt",
                    vendor_response_hash=digest,
                    adjustment="raw",
                    bar=bar,
                )


def replay(framed, session, starts, subscribed, deadline):
    (market,) = schedule(session.isoformat(), session.isoformat()).itertuples()
    starts = tuple(starts)
    end = starts[-1] + FIVE_MINUTES
    if market.close < end or subscribed >= starts[0] + probe.DELAY or deadline < end + probe.DELAY:
        raise ValueError("Expected a subscription covering the scheduled delayed candle windows")
    observations = tuple(minute_observations(framed, session, starts[0], end, subscribed, deadline))
    windows = []
    for start in starts:
        until = start + FIVE_MINUTES + probe.DELAY
        cutoffs = {}
        for phase, cutoff in (("scheduled_close", until), ("capture_deadline", deadline)):
            symbols = {}
            for symbol in probe.SYMBOLS:
                selected = (row for row in observations if row.symbol == symbol)
                result = assemble_five_minute_receipt(
                    selected, session_open=market.open, start=start, as_of=cutoff
                )
                item = result.observation
                symbols[symbol] = {
                    "status": "ready" if item is not None else "unavailable",
                    "missing_minute_starts_utc": [
                        stamp.isoformat() for stamp in result.missing_minute_starts
                    ],
                    "duplicate_minute_starts_utc": [
                        stamp.isoformat() for stamp in result.duplicate_minute_starts
                    ],
                    **(
                        {
                            "available_at_utc": item.available_at.isoformat(),
                            "component_digest": item.vendor_response_hash,
                        }
                        if item is not None
                        else {}
                    ),
                }
            cutoffs[phase] = {"as_of_utc": cutoff.isoformat(), "symbols": symbols}
        windows.append({"candle_start_utc": start.isoformat(), "cutoffs": cutoffs})
    return {"session_date_et": session.isoformat(), "feed": probe.FEED, "windows": windows}


def replay_attempt(attempt, *, preflight):
    if preflight:
        name, digest_key = "bar-frames.jsonl", "bar_frames_sha256"
    else:
        name, digest_key = "frames.jsonl", "frames_sha256"
    raw = probe.safe_read(attempt / "manifest.json")
    manifest = json.loads(raw)
    frames = probe.safe_read(attempt / name)
    checksum = sha256(frames).hexdigest()
    if checksum != manifest[digest_key]:
        raise ValueError("Delayed SIP candle frame checksum mismatch")
    subscription = manifest["subscription"]
    if not subscription:
        raise ValueError("No delayed SIP bar subscription receipt")
    probe.acknowledged_channels(subscription["raw"], include_bars=True)
    if preflight:
        if (manifest["scope"], manifest["endpoint"], manifest["feed"]) != (
            "regular_session_delayed_sip_five_minute_preflight",
            probe.URL,
            probe.FEED,
        ):
            raise ValueError("Expected the regular-session delayed SIP candle preflight")
        start = probe.parse_utc(manifest["candle_start_utc"])
        starts = (start,)
        session = start.astimezone(EASTERN).date()
        end = start + FIVE_MINUTES
        if probe.parse_utc(manifest["candle_end_utc"]) != end:
            raise ValueError("Delayed SIP preflight candle interval disagrees with the receipt")
        nominal = end + probe.DELAY
        deadline = nominal + probe.CAPTURE_GRACE
        finished = probe.parse_utc(manifest["finished_at_utc"])
        if (
            probe.parse_utc(manifest["deadline_utc"]) != deadline
            or probe.parse_utc(manifest["nominal_close_cutoff_utc"]) != nominal
            or finished < deadline
            or manifest["interruption"]
        ):
            raise ValueError("Delayed SIP candle preflight is incomplete")
    else:
        verified = probe.verify(attempt)
        if (
            verified["status"] != "verified_capture"
            or verified.get("opening_minutes") != probe.COMPARISON_MINUTES
            or verified["manifest_sha256"] != sha256(raw).hexdigest()
            or verified["frames_sha256"] != checksum
        ):
            raise ValueError("Expected one verified 15-minute delayed SIP comparison capture")
        session = date.fromisoformat(verified["session_date_et"])
        opened = probe.parse_utc(verified["exchange_open_at"])
        starts = tuple(opened + offset * probe.MINUTE for offset in probe.REFERENCE_MINUTES)
        deadline = probe.parse_utc(verified["capture_deadline_at"])
        finished = probe.parse_utc(manifest["finished_at"])
    subscribed = probe.parse_utc(subscription["received_at"])
    started = probe.parse_utc(manifest["started_at_utc"] if preflight else manifest["started_at"])
    if not started <= subscribed <= finished:
        raise ValueError("Delayed SIP candle subscription is outside the capture clock")
    report = replay(frames, session, starts, subscribed, deadline)
    return {
        "scope": "delayed_sip_candle_receipts_only",
        "capture_type": "regular_session_preflight" if preflight else "opening_comparison",
        "manifest_sha256": sha256(raw).hexdigest(),
        "frames_sha256": checksum,
        "capture_finished_at_utc": finished.isoformat(),
        **report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--preflight", type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        if args.preflight is not None:
            attempt = _check(args.preflight, collection=True)
        else:
            root = _check(args.root, collection=True)
            parent = checked(
                probe.opening_archive_parent(root, args.session, probe.COMPARISON_MINUTES)
            )
            attempts = sorted(parent.glob("attempt-*"))
            if len(attempts) != 1:
                raise ValueError("Expected one retained delayed SIP comparison capture")
            (attempt,) = attempts
        result = replay_attempt(checked(attempt), preflight=args.preflight is not None)
        if args.retain:
            publish_timed_report(attempt / "candle-replay.json", result)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
