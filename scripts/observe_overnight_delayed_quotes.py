"""Measure delayed SIP receipts at the overnight launch and early-session transition."""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from audit_employment_quote_window import NEW_YORK, SYMBOLS, WINDOW, summarize
from audit_overnight_quote_rollout import EARLY_WINDOW, SESSIONS, windows
from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from observe_employment_iex_quotes import (
    parse_inbound,
    replay_subscription,
    retain_frame,
    subscribe,
)
from opening_receipt_publication import marker_for, publish_timed_report, read_timed_report
from probe_alpaca_stream import StreamError, decode_message
from probe_delayed_sip_trades import CAPTURE_GRACE, DELAY, FEED, URL, connection
from verify_alpaca_stream import parse_utc
from websockets.exceptions import WebSocketException

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/overnight-delayed-quote-receipts-v1")
SESSION = SESSIONS["launch"]
START_LEAD = timedelta(seconds=90)
REFERENCE_LEAD = timedelta(minutes=6)
SOURCE = "Delayed SIP"
REFERENCE_CHANNELS = {"s": "statuses", "l": "lulds"}
HISTORICAL_WINDOWS = {"overnight-opening": "overnight_boundary", "early-session": EARLY_WINDOW}
PHASES = tuple(HISTORICAL_WINDOWS)


def marks(phase=PHASES[0]):
    if phase not in HISTORICAL_WINDOWS:
        raise ValueError("Unknown overnight observation phase")
    periods, _, _ = windows(SESSION)
    mark, _ = periods[HISTORICAL_WINDOWS[phase]]
    return mark - WINDOW, mark, mark + WINDOW


def capture_parent(root, phase):
    if phase not in HISTORICAL_WINDOWS:
        raise ValueError("Unknown overnight observation phase")
    parent = root / ARCHIVE / SESSION.isoformat()
    return safe_path(parent if phase == PHASES[0] else parent / phase)


async def collect(
    attempt, credentials, *, preflight=False, include_reference_data=False, phase=PHASES[0]
):
    start, mark, end = marks(phase)
    earliest = mark - REFERENCE_LEAD if include_reference_data else start
    started = datetime.now(UTC)
    if not preflight and not earliest + DELAY - START_LEAD <= started < start + DELAY:
        raise ValueError("Start the capture before the delayed overnight quote window")
    deadline = end + DELAY + CAPTURE_GRACE
    attempt.mkdir(mode=0o700, parents=True)
    interruption = None
    frames = attempt / "frames.jsonl"
    with frames.open("x", encoding="utf-8") as output:
        try:
            async with connection() as stream:
                await subscribe(
                    stream,
                    credentials,
                    output,
                    include_status=include_reference_data,
                    include_lulds=include_reference_data,
                    source=SOURCE,
                )
                if not preflight:
                    timeout = asyncio.timeout(
                        max(0, (deadline - datetime.now(UTC)).total_seconds())
                    )
                    try:
                        async with timeout:
                            while datetime.now(UTC) < deadline:
                                await retain_frame(stream, output, SOURCE)
                    except TimeoutError:
                        if not timeout.expired():
                            raise
        except StreamError as error:
            interruption = str(error)
        except (OSError, TimeoutError, WebSocketException) as error:
            interruption = type(error).__name__
        output.flush()
        os.fsync(output.fileno())
    manifest = {
        "mode": "preflight" if preflight else "capture",
        "endpoint": URL,
        "feed": FEED,
        "regular_session_date_et": SESSION.isoformat(),
        "requested_quotes": list(SYMBOLS),
        **({"phase": phase} if phase != PHASES[0] else {}),
        **({"reference_data_requested": True} if include_reference_data else {}),
        "started_at_utc": started.isoformat(),
        "finished_at_utc": datetime.now(UTC).isoformat(),
        "frames_sha256": sha256(frames.read_bytes()).hexdigest(),
        "interruption": interruption,
    }
    manifest_path = safe_path(attempt / "manifest.json")
    if preflight:
        publish(manifest_path, manifest)
    else:
        publish_timed_report(manifest_path, manifest)


def reference_record(received, event, row):
    record = {
        "event_at_utc": event.isoformat(),
        "received_at_utc": received.isoformat(),
        "tape": row.get("z"),
    }
    if row["T"] == "l":
        return {
            **record,
            "indicator": row.get("i"),
            "upper_price": str(row["u"]) if row.get("u") is not None else None,
            "lower_price": str(row["d"]) if row.get("d") is not None else None,
        }
    return {**record, "status_code": row.get("sc"), "reason_code": row.get("rc")}


def acknowledged_reference_symbols(acknowledgement):
    channels = {}
    for channel in REFERENCE_CHANNELS.values():
        symbols = acknowledgement.get(channel)
        channels[channel] = (
            [symbol for symbol in SYMBOLS if symbol in symbols] if isinstance(symbols, list) else []
        )
    return channels


def checkpoint_status(subscribed, window_start, through, cutoff):
    if subscribed is None or cutoff < subscribed:
        return "not_observed"
    if subscribed <= window_start and through is not None and cutoff <= through:
        return "observed"
    return "partial"


def reference_report(records, acknowledgement, subscribed, start, mark, end, deadline, *, through):
    acknowledged = acknowledged_reference_symbols(acknowledgement)
    delayed_start = start + DELAY
    return {
        "acknowledged_symbols": acknowledged,
        "subscription_covers_reference_start": subscribed is not None
        and subscribed <= delayed_start,
        "event_window_start_utc": start.isoformat(),
        "checkpoints": {
            name: {
                "receipt_cutoff_utc": cutoff.isoformat(),
                "coverage": {
                    symbol: {
                        channel: (
                            checkpoint_status(subscribed, delayed_start, through, cutoff)
                            if symbol in acknowledged[channel]
                            else "subscription_unverified"
                        )
                        for channel in REFERENCE_CHANNELS.values()
                    }
                    for symbol in SYMBOLS
                },
                "symbols": {
                    symbol: {
                        channel: [
                            record
                            for received, record in records[symbol][channel]
                            if received <= cutoff
                        ]
                        for channel in REFERENCE_CHANNELS.values()
                    }
                    for symbol in SYMBOLS
                },
            }
            for name, cutoff in (
                ("delayed_open", mark + DELAY),
                ("delayed_window_end", end + DELAY),
                ("capture_deadline", deadline),
            )
        },
    }


def read_capture(attempt, *, phase=PHASES[0]):
    manifest = json.loads(safe_path(attempt / "manifest.json").read_bytes())
    return _read_capture(attempt, manifest, phase)


def _read_capture(attempt, manifest, phase):
    raw = safe_path(attempt / "frames.jsonl").read_bytes()
    start, mark, end = marks(phase)
    deadline = end + DELAY + CAPTURE_GRACE
    started, finished = (parse_utc(manifest[f"{key}_at_utc"]) for key in ("started", "finished"))
    preflight = manifest["mode"] == "preflight"
    includes_reference = manifest.get("reference_data_requested", False)
    reference_start = mark - REFERENCE_LEAD
    earliest = reference_start if includes_reference else start
    if (
        manifest["mode"] not in {"capture", "preflight"}
        or manifest["endpoint"] != URL
        or manifest["feed"] != FEED
        or manifest.get("phase", PHASES[0]) != phase
        or manifest["regular_session_date_et"] != SESSION.isoformat()
        or manifest["requested_quotes"] != list(SYMBOLS)
        or type(includes_reference) is not bool
        or manifest["frames_sha256"] != sha256(raw).hexdigest()
        or finished < started
        or (not preflight and not earliest + DELAY - START_LEAD <= started < start + DELAY)
    ):
        raise ValueError("Overnight delayed quote receipt provenance disagrees")

    frames = list(parse_inbound(raw, started, finished, SOURCE))
    interruption = manifest["interruption"]
    subscribed = None
    acknowledgement = {}
    if len(frames) >= 3:
        try:
            subscribed, _ = replay_subscription(frames, SOURCE)
            acknowledgement = decode_message(frames[2][1])[0]
        except StreamError:
            if interruption is None:
                raise
    elif interruption is None:
        raise ValueError("Incomplete delayed SIP handshake without interruption evidence")
    report = {
        **manifest,
        "overnight_event_date_et": mark.astimezone(NEW_YORK).date().isoformat(),
        "subscribed_at_utc": subscribed.isoformat() if subscribed else None,
    }
    reference = {
        symbol: {channel: [] for channel in REFERENCE_CHANNELS.values()} for symbol in SYMBOLS
    }
    if preflight:
        if includes_reference:
            report["reference_data"] = {
                "acknowledged_symbols": acknowledged_reference_symbols(acknowledgement)
            }
        return {**report, "status": "subscription_confirmed" if subscribed else "unverified"}, {}

    delayed_end = end + DELAY
    complete = (
        subscribed is not None
        and subscribed <= start + DELAY
        and finished >= deadline
        and interruption is None
    )
    checkpoints = {
        "undelayed_window_end": end,
        "delayed_window_end": delayed_end,
        "capture_deadline": deadline,
    }
    quotes = {symbol: [] for symbol in SYMBOLS}
    through = min(finished, deadline) if interruption is None else subscribed
    data = frames[3:] if subscribed else []
    if data and interruption:
        try:
            decode_message(data[-1][1])
        except StreamError as error:
            if str(error) != interruption:
                raise
            data.pop()
    for received, payload in data:
        if received > deadline:
            break
        for row in decode_message(payload, parse_float=Decimal):
            symbol = row.get("S")
            kind = row["T"]
            if symbol not in quotes or (
                kind != "q" and not (includes_reference and kind in REFERENCE_CHANNELS)
            ):
                raise ValueError("Unexpected message in the delayed SIP quote stream")
            event = timestamp(row)
            if event > received:
                raise ValueError("Delayed SIP event is dated after receipt")
            if kind == "q" and start <= event < end:
                quotes[symbol].append((received, event, row))
            elif kind in REFERENCE_CHANNELS and reference_start <= event < end:
                reference[symbol][REFERENCE_CHANNELS[kind]].append(
                    (received, reference_record(received, event, row))
                )
        if interruption is not None:
            through = received
    if includes_reference:
        report["reference_data"] = reference_report(
            reference,
            acknowledgement,
            subscribed,
            reference_start,
            mark,
            end,
            deadline,
            through=through,
        )
    return {
        **report,
        "status": "verified_capture" if complete else "incomplete_capture",
        "coverage_through_utc": through.isoformat() if through is not None else None,
        "event_window_utc": {
            "start": start.isoformat(),
            "boundary": mark.isoformat(),
            "end": end.isoformat(),
        },
        "quote_checkpoints": {
            label: (
                {
                    "cutoff_utc": cutoff.isoformat(),
                    "status": checkpoint_status(subscribed, start + DELAY, through, cutoff),
                    "symbols": {
                        symbol: summarize(
                            (
                                (event, row)
                                for received, event, row in entries
                                if received <= cutoff
                            ),
                            start,
                            mark,
                            end,
                        )
                        for symbol, entries in quotes.items()
                    },
                }
                if subscribed and subscribed <= cutoff
                else {"cutoff_utc": cutoff.isoformat(), "status": "not_observed"}
            )
            for label, cutoff in checkpoints.items()
        },
        "first_post_boundary_quote_received_at_utc": {
            symbol: next((r.isoformat() for r, event, _ in rows if event >= mark), None)
            for symbol, rows in quotes.items()
        },
    }, quotes


def verify(attempt, *, phase=PHASES[0]):
    report, _ = read_capture(attempt, phase=phase)
    return report


def read_published_capture(attempt, as_of, *, phase=PHASES[0]):
    path = safe_path(attempt / "manifest.json")
    published = read_timed_report(path, as_of)
    if published is None:
        return None
    raw, available = published
    manifest = json.loads(raw)
    if parse_utc(manifest["finished_at_utc"]) > available:
        raise ValueError("Manifest publication precedes capture completion")
    if manifest["mode"] != "capture":
        raise ValueError("Published overnight manifest must describe a scheduled capture")
    report, rows = _read_capture(attempt, manifest, phase)
    return report, rows, sha256(raw).hexdigest(), available


def recover_capture_publication(attempt, *, phase):
    path = safe_path(attempt / "manifest.json")
    if marker_for(path).exists():
        return
    manifest = json.loads(path.read_bytes())
    if manifest["mode"] != "capture" or parse_utc(manifest["finished_at_utc"]) > datetime.now(UTC):
        raise ValueError("Cannot recover publication for an unfinished scheduled capture")
    _read_capture(attempt, manifest, phase)
    publish_timed_report(path, manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "preflight", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--include-reference-data", action="store_true")
    parser.add_argument("--phase", choices=PHASES, default=PHASES[0])
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        parent = capture_parent(root, args.phase)
        attempt = safe_path(
            parent / "preflight" / uuid4().hex if args.mode == "preflight" else parent / "capture"
        )
        if args.mode != "verify":
            asyncio.run(
                collect(
                    attempt,
                    Credentials.from_environment(),
                    preflight=args.mode == "preflight",
                    include_reference_data=args.include_reference_data,
                    phase=args.phase,
                )
            )
        if args.mode == "preflight":
            report = verify(attempt, phase=args.phase)
        else:
            if args.mode == "verify":
                recover_capture_publication(attempt, phase=args.phase)
            published = read_published_capture(attempt, datetime.now(UTC), phase=args.phase)
            if published is None:
                raise ValueError("Overnight capture publication is not yet available")
            report, _, _, _ = published
        publish(safe_path(attempt / "report.json"), report)
    except (*INCOMPLETE, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return int(report["status"] not in {"verified_capture", "subscription_confirmed"})


if __name__ == "__main__":
    raise SystemExit(main())
