"""Capture one delayed SIP opening trade window and verify its receipt evidence."""

import argparse
import asyncio
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256 as hash_bytes
from pathlib import Path
from uuid import uuid4

from check_forward_coverage import DEFAULT_ROOT
from probe_alpaca_stream import SYMBOLS, StreamError, decode_message, receive
from verify_alpaca_stream import parse_utc, safe_read
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256, write_json
from tradingbuddy.research.alpaca_trade_window import utc_timestamp
from tradingbuddy.research.registration import publish

FEED = "delayed_sip"
URL = f"wss://stream.data.alpaca.markets/v2/{FEED}"
ARCHIVE = Path("data/quarantine/alpaca-delayed-sip-opening-trades")
MINUTE = timedelta(minutes=1)
DELAY = 15 * MINUTE
OPENING_LENGTH = 2 * MINUTE
OPENING_MINUTES = OPENING_LENGTH // MINUTE
REFERENCE_MINUTES = (5, 10)
CAPTURE_GRACE = timedelta(seconds=45)
TRADE_CHANNELS = ("trades", "corrections", "cancelErrors")


def opening_time(session: date) -> datetime:
    calendar = schedule(session.isoformat(), session.isoformat())
    if len(calendar) != 1:
        raise ValueError("The delayed trade probe requires an XNYS session")
    return calendar.open.iloc[0].to_pydatetime()


def validate_opening_minutes(minutes):
    if type(minutes) is not int or minutes not in (OPENING_MINUTES, REFERENCE_MINUTES[-1]):
        raise ValueError("Expected the two-minute or ten-minute opening observation")
    return minutes


def opening_archive_parent(root, session, minutes=OPENING_MINUTES):
    base = root / ARCHIVE
    if validate_opening_minutes(minutes) != OPENING_MINUTES:
        base /= f"reference-{minutes}m"
    return base / session.isoformat()


def reference_clocks(opened):
    return {
        length: (opened + length * MINUTE, opened + length * MINUTE + DELAY)
        for length in REFERENCE_MINUTES
    }


def acknowledged_channels(raw: str) -> dict[str, list[str] | None]:
    messages = decode_message(raw)
    if len(messages) != 1 or messages[0]["T"] != "subscription":
        raise StreamError("Expected a delayed SIP subscription acknowledgement")
    channels = {name: messages[0].get(name) for name in TRADE_CHANNELS}
    trades = channels["trades"]
    if not isinstance(trades, list) or sorted(trades) != sorted(SYMBOLS):
        raise StreamError("Delayed SIP did not acknowledge both trade symbols")
    return channels


async def subscribe(stream, credentials):
    async with asyncio.timeout(10):
        _, _, hello = await receive(stream)
        if hello != [{"T": "success", "msg": "connected"}]:
            raise StreamError("Delayed SIP did not confirm connection")
        await stream.send(
            json.dumps({"action": "auth", "key": credentials.key, "secret": credentials.secret})
        )
        _, _, auth = await receive(stream)
        if auth != [{"T": "success", "msg": "authenticated"}]:
            raise StreamError("Delayed SIP did not confirm authentication")
        await stream.send(json.dumps({"action": "subscribe", "trades": SYMBOLS}))
        raw, received, _ = await receive(stream)
        acknowledged_channels(raw)
        return {"received_at": received.isoformat(), "raw": raw}


def connection():
    return connect(URL, open_timeout=5, close_timeout=2, max_size=4 * 1024 * 1024)


async def capture(attempt, session, opened, credentials, *, minutes=OPENING_MINUTES):
    deadline = opened + validate_opening_minutes(minutes) * MINUTE + DELAY + CAPTURE_GRACE
    started = datetime.now(UTC)
    subscription = interruption = None
    frames = attempt / "frames.jsonl"
    with frames.open("x", encoding="utf-8") as output:
        try:
            async with connection() as stream:
                subscription = await subscribe(stream, credentials)
                while (remaining := (deadline - datetime.now(UTC)).total_seconds()) > 0:
                    timeout = asyncio.timeout(remaining)
                    try:
                        async with timeout:
                            raw, received, _ = await receive(stream)
                    except TimeoutError:
                        if not timeout.expired():
                            raise
                        break
                    if received > deadline:
                        break
                    output.write(
                        json.dumps({"received_at": received.isoformat(), "raw": raw}) + "\n"
                    )
        except StreamError as error:
            interruption = str(error)
        except (OSError, TimeoutError, WebSocketException) as error:
            interruption = type(error).__name__
    write_json(
        attempt / "manifest.json",
        {
            "provider": URL,
            "feed": FEED,
            "session_date_et": session.isoformat(),
            "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "subscription": subscription,
            "interruption": interruption,
            "frames_sha256": sha256(frames),
            **({"opening_minutes": minutes} if minutes != OPENING_MINUTES else {}),
        },
    )


async def preflight(credentials):
    async with connection() as stream:
        return await subscribe(stream, credentials)


def verify(attempt):
    manifest_bytes = safe_read(attempt / "manifest.json")
    manifest = json.loads(manifest_bytes)
    if (manifest["feed"], manifest["provider"]) != (FEED, URL):
        raise ValueError("Unexpected provider or feed in delayed SIP receipt")
    session = date.fromisoformat(manifest["session_date_et"])
    opened = opening_time(session)
    minutes = validate_opening_minutes(manifest.get("opening_minutes", OPENING_MINUTES))
    event_end = opened + minutes * MINUTE
    cutoff = event_end + DELAY
    deadline = cutoff + CAPTURE_GRACE
    started, finished = (parse_utc(manifest[name]) for name in ("started_at", "finished_at"))
    if not opened + DELAY - 2 * MINUTE <= started < opened + DELAY or finished < started:
        raise ValueError("Delayed SIP capture timestamps are outside the scheduled window")

    frames = safe_read(attempt / "frames.jsonl")
    digest = hash_bytes(frames).hexdigest()
    if digest != manifest["frames_sha256"]:
        raise ValueError("Delayed SIP frame checksum mismatch")
    subscription = manifest["subscription"]
    subscribed = parse_utc(subscription["received_at"]) if subscription else None
    channels = acknowledged_channels(subscription["raw"]) if subscription else None
    blockers = []
    if subscribed is None or not started <= subscribed < opened + DELAY:
        blockers.append("subscription_did_not_precede_delayed_open")
    if manifest["interruption"] or finished < deadline:
        blockers.append("capture_incomplete_or_interrupted")

    types, opening_trades, at_delayed_cutoff = Counter(), Counter(), Counter()
    first_opening_receipt = {}
    clocks = reference_clocks(opened) if minutes != OPENING_MINUTES else {}
    reference_counts = {length: Counter() for length in clocks}
    tapes = set()
    previous = subscribed
    for line in frames.splitlines():
        frame = json.loads(line)
        received = parse_utc(frame["received_at"])
        if previous is None or not previous <= received <= min(deadline, finished):
            raise ValueError("Delayed SIP frame receipt is outside the connected interval")
        previous = received
        for message in decode_message(frame["raw"]):
            kind, symbol = message["T"], message.get("S")
            if kind not in ("t", "c", "x") or symbol not in SYMBOLS:
                raise ValueError("Unexpected message in delayed SIP trade capture")
            event = utc_timestamp(message["t"])
            if event > received:
                raise ValueError("Delayed SIP event is dated after receipt")
            types[kind] += 1
            tapes.add(message["z"])
            if kind == "t" and opened <= event < event_end:
                opening_trades[symbol] += 1
                first_opening_receipt.setdefault(symbol, received.isoformat())
                if received <= cutoff:
                    at_delayed_cutoff[symbol] += 1
                for length, (event_stop, receipt_cutoff) in clocks.items():
                    if event < event_stop and received <= receipt_cutoff:
                        reference_counts[length][symbol, (event - opened) // MINUTE] += 1
    if not all(opening_trades[symbol] for symbol in SYMBOLS):
        blockers.append("opening_trade_unobserved")
    result = {
        "status": "verified_capture" if not blockers else "incomplete_capture",
        "blockers": blockers,
        "feed": FEED,
        "session_date_et": session.isoformat(),
        "exchange_open_at": opened.isoformat(),
        "event_window_end": event_end.isoformat(),
        "delayed_receipt_cutoff_at": cutoff.isoformat(),
        "capture_deadline_at": deadline.isoformat(),
        "acknowledged_channels": channels,
        "tapes_observed": sorted(tapes),
        "captured_message_counts": {kind: types[kind] for kind in ("t", "c", "x")},
        "opening_trade_messages": {symbol: opening_trades[symbol] for symbol in SYMBOLS},
        "opening_trade_messages_by_delayed_cutoff": {
            symbol: at_delayed_cutoff[symbol] for symbol in SYMBOLS
        },
        "first_opening_trade_receipt_by_symbol": first_opening_receipt,
        "manifest_sha256": hash_bytes(manifest_bytes).hexdigest(),
        "frames_sha256": digest,
    }
    if clocks:
        result["opening_minutes"] = minutes
        result["reference_receipt_checkpoints"] = {
            str(length): {
                "reference_event_cutoff_utc": event_stop.isoformat(),
                "delayed_receipt_cutoff_utc": receipt_cutoff.isoformat(),
                "symbols": {
                    symbol: {
                        "trade_messages_received": sum(
                            reference_counts[length][symbol, offset] for offset in range(length)
                        ),
                        "missing_minute_starts_utc": [
                            (opened + offset * MINUTE).isoformat()
                            for offset in range(length)
                            if not reference_counts[length][symbol, offset]
                        ],
                    }
                    for symbol in SYMBOLS
                },
            }
            for length, (event_stop, receipt_cutoff) in clocks.items()
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--verify", type=Path)
    mode.add_argument("--preflight", action="store_true")
    parser.add_argument(
        "--opening-minutes",
        type=int,
        choices=(OPENING_MINUTES, REFERENCE_MINUTES[-1]),
        default=OPENING_MINUTES,
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        if args.preflight:
            result = asyncio.run(preflight(Credentials.from_environment()))
            print(json.dumps(acknowledged_channels(result["raw"])))
            return 0
        if args.verify is None:
            opened = opening_time(args.session)
            if not opened + DELAY - 2 * MINUTE <= datetime.now(UTC) < opened + DELAY:
                raise ValueError("Start the capture before the expected delayed open")
            root = _check(args.root, collection=True)
            parent = opening_archive_parent(root, args.session, args.opening_minutes)
            if not root.is_dir() or _check(parent, collection=True) != parent:
                raise ValueError("Invalid private delayed SIP archive root")
            attempt = parent / f"attempt-{uuid4().hex}"
            attempt.mkdir(mode=0o700, parents=True)
            asyncio.run(
                capture(
                    attempt,
                    args.session,
                    opened,
                    Credentials.from_environment(),
                    minutes=args.opening_minutes,
                )
            )
        else:
            attempt = _check(args.verify, collection=True)
        report = verify(attempt)
        output = attempt / "verification.json"
        if _check(output, collection=True) != output:
            raise ValueError("Symlink in delayed SIP verification path")
        publish(output, report)
        print(json.dumps(report, sort_keys=True))
        return int(report["status"] != "verified_capture")
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, MissingCredentials) as error:
        parser.error(str(error))
    except (TimeoutError, WebSocketException) as error:
        parser.error(f"Delayed SIP transport failed: {type(error).__name__}")


if __name__ == "__main__":
    raise SystemExit(main())
