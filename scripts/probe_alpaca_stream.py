"""Capture opening minutes of Alpaca IEX bar arrivals for a readiness check."""

import argparse
import asyncio
import json
import os
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256 as hash_bytes
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256, write_json

SYMBOLS = ("XLF", "SPY")
MINUTE = timedelta(minutes=1)
FEED = "iex"
URL = "wss://stream.data.alpaca.markets/v2/iex"
ARCHIVE = Path("data/quarantine/alpaca-stream-readiness")
PROBE_MINUTES = 2
MODEL_MINUTES = 30


class StreamError(ValueError):
    pass


def decode_message(raw):
    try:
        if not isinstance(raw, str):
            raise StreamError("Expected a text frame from Alpaca")
        messages = json.loads(raw)
        if not isinstance(messages, list) or not messages:
            raise StreamError("Expected a nonempty Alpaca message array")
        for message in messages:
            if not isinstance(message, dict) or not isinstance(message.get("T"), str):
                raise StreamError("Invalid Alpaca message type")
            if message["T"] == "error":
                code = message.get("code")
                label = code if type(code) is int else "unknown"
                raise StreamError(f"Alpaca stream error {label}")
    except json.JSONDecodeError:
        raise StreamError("Invalid JSON from Alpaca") from None
    return messages


async def receive(stream):
    raw = await stream.recv()
    received = datetime.now(UTC)
    return raw, received, decode_message(raw)


def requested_channels(include_updates):
    channels = {"bars": list(SYMBOLS)}
    if include_updates:
        channels["updatedBars"] = list(SYMBOLS)
    return channels


def check_subscription(messages, include_updates):
    if len(messages) != 1 or messages[0].get("T") != "subscription":
        raise StreamError("Alpaca stream did not confirm subscription")
    for channel, symbols in requested_channels(include_updates).items():
        confirmed = messages[0].get(channel)
        if (
            not isinstance(confirmed, list)
            or len(confirmed) != len(symbols)
            or any(symbol not in confirmed for symbol in symbols)
        ):
            raise StreamError(f"Alpaca did not confirm both requested symbols on {channel}")


async def subscribe(stream, credentials, *, include_updates=False):
    async with asyncio.timeout(10):
        _, _, hello = await receive(stream)
        if hello != [{"T": "success", "msg": "connected"}]:
            raise StreamError("Alpaca stream did not confirm connection")
        await stream.send(
            json.dumps({"action": "auth", "key": credentials.key, "secret": credentials.secret})
        )
        _, _, auth = await receive(stream)
        if auth != [{"T": "success", "msg": "authenticated"}]:
            raise StreamError("Alpaca stream did not confirm authentication")
        await stream.send(
            json.dumps({"action": "subscribe", **requested_channels(include_updates)})
        )
        raw, received, messages = await receive(stream)
        check_subscription(messages, include_updates)
        return {"received_at": received.isoformat(), "raw": raw}


def opening_observations(raw, messages, received, opening, session, *, minutes=PROBE_MINUTES):
    return [
        item
        for _, item in opening_bar_events(
            raw, messages, received, opening, session, minutes=minutes
        )
    ]


def opening_bar_events(
    raw, messages, received, opening, session, *, minutes=PROBE_MINUTES, include_updates=False
):
    digest = hash_bytes(raw.encode()).hexdigest()
    observations = []
    allowed = ("b", "u") if include_updates else ("b",)
    for message in messages:
        if message["T"] not in allowed or message.get("S") not in SYMBOLS:
            raise StreamError("Unexpected channel or symbol in opening bar stream")
        try:
            stamp = pd.Timestamp(message["t"])
            if stamp.utcoffset() is None:
                raise ValueError
            stamp = stamp.astimezone(UTC)
        except (KeyError, TypeError, ValueError):
            raise StreamError("Bar timestamp was missing or invalid") from None
        if not opening <= stamp < opening + minutes * MINUTE:
            continue
        if (stamp - opening) % MINUTE:
            raise StreamError("Bar timestamp was off the opening minute grid")
        ended = stamp + MINUTE
        try:
            bar = Bar(
                start=stamp,
                end=ended,
                open=message["o"],
                high=message["h"],
                low=message["l"],
                close=message["c"],
                volume=message["v"],
            )
        except (KeyError, ValidationError):
            raise StreamError("Opening bar had invalid OHLCV") from None
        if bar.volume == 0:
            raise StreamError("Opening bar had zero volume")
        observation = MarketObservation(
            event_time=stamp,
            available_at=max(ended, received),
            session_date=session,
            instrument_id=message["S"],
            symbol=message["S"],
            feed=FEED,
            exchange_timestamp=stamp,
            received_time=received,
            retrieval_time=received,
            availability_basis="observed_receipt",
            vendor_response_hash=digest,
            adjustment="raw",
            bar=bar,
        )
        observations.append((message["T"], observation))
    return observations


def arrival_record(observation):
    return {
        "symbol": observation.symbol,
        "event_time": observation.event_time.isoformat(),
        "bar_end": observation.bar.end.isoformat(),
        "available_at": observation.available_at.isoformat(),
        "receive_delay_ms": round(
            (observation.received_time - observation.bar.end).total_seconds() * 1000, 3
        ),
    }


def opening_bounds(session, *, minutes=PROBE_MINUTES):
    calendar = schedule(session.isoformat(), session.isoformat())
    if len(calendar) != 1:
        raise ValueError("The probe requires an exchange session")
    opening = calendar.open.iloc[0].to_pydatetime()
    return opening, opening + minutes * MINUTE + timedelta(seconds=45)


def opening_archive(root, session, minutes):
    base = root / ARCHIVE
    if minutes == MODEL_MINUTES:
        base /= "full-opening"
    return base / session.isoformat()


def websocket():
    return connect(URL, open_timeout=5, close_timeout=2, max_size=256 * 1024)


async def capture(
    archive,
    session,
    opening,
    deadline,
    credentials,
    *,
    minutes=PROBE_MINUTES,
    include_updates=False,
):
    frames = archive / "frames.jsonl"
    started = datetime.now(UTC)
    subscriptions, interruptions, arrivals, revisions = [], [], [], []
    with frames.open("x", encoding="utf-8") as output:
        for _ in range(2):
            if datetime.now(UTC) >= deadline:
                break
            try:
                async with websocket() as stream:
                    subscriptions.append(
                        await subscribe(stream, credentials, include_updates=include_updates)
                    )
                    while (remaining := (deadline - datetime.now(UTC)).total_seconds()) > 0:
                        capture_timeout = asyncio.timeout(remaining)
                        try:
                            async with capture_timeout:
                                raw, received, messages = await receive(stream)
                        except TimeoutError:
                            if not capture_timeout.expired():
                                raise
                            break
                        if received > deadline:
                            break
                        selected = opening_bar_events(
                            raw,
                            messages,
                            received,
                            opening,
                            session,
                            minutes=minutes,
                            include_updates=include_updates,
                        )
                        if selected:
                            output.write(
                                json.dumps({"received_at": received.isoformat(), "raw": raw}) + "\n"
                            )
                            output.flush()
                            os.fsync(output.fileno())
                            for channel, item in selected:
                                destination = arrivals if channel == "b" else revisions
                                destination.append(arrival_record(item))
                break
            except StreamError as error:
                interruptions.append(str(error))
                break
            except (OSError, TimeoutError, WebSocketException) as error:
                interruptions.append(type(error).__name__)
    counts = Counter((item["symbol"], item["event_time"]) for item in arrivals)
    expected = [
        (symbol, (opening + i * MINUTE).isoformat()) for symbol in SYMBOLS for i in range(minutes)
    ]
    missing = [item for item in expected if counts[item] == 0]
    duplicates = [item for item in expected if counts[item] > 1]
    early = any(item["receive_delay_ms"] < 0 for item in arrivals)
    finished = datetime.now(UTC)
    subscription_times = [receipt["received_at"] for receipt in subscriptions]
    covered_opening = (
        len(subscriptions) == 1 and datetime.fromisoformat(subscription_times[0]) < opening + MINUTE
    )
    passed = (
        not (missing or duplicates or early or interruptions)
        and covered_opening
        and finished >= deadline
    )
    write_json(
        archive / "manifest.json",
        {
            "status": "complete" if passed else "incomplete",
            "feed": FEED,
            "provider": URL,
            "subscription": requested_channels(include_updates),
            "session_date_et": session.isoformat(),
            "first_minute_utc": opening.isoformat(),
            "last_minute_utc": (opening + (minutes - 1) * MINUTE).isoformat(),
            "deadline_utc": deadline.isoformat(),
            "started_at": started.isoformat(),
            "finished_at": finished.isoformat(),
            "adjustment": "raw_stream",
            "websockets_version": version("websockets"),
            "subscriptions_at": subscription_times,
            "interruptions": interruptions,
            "record_count": len(arrivals),
            "missing": missing,
            "duplicates": duplicates,
            "bar_before_end": early,
            "arrivals": arrivals,
            "frames_sha256": sha256(frames),
            **(
                {"subscription_frames": subscriptions, "revision_arrivals": revisions}
                if include_updates
                else {}
            ),
        },
    )
    print(f"{len(expected) - len(missing)}/{len(expected)} opening bars observed")
    print(f"Readiness receipt: {archive / 'manifest.json'}")
    return int(not passed)


async def preflight(credentials, *, include_updates=False):
    async with websocket() as stream:
        await subscribe(stream, credentials, include_updates=include_updates)
    channels = ", ".join(requested_channels(include_updates))
    print(f"Alpaca confirmed the IEX channels for XLF and SPY: {channels}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--preflight", action="store_true")
    parser.add_argument(
        "--minutes", type=int, choices=(PROBE_MINUTES, MODEL_MINUTES), default=PROBE_MINUTES
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--include-updates", action="store_true", help="Capture the updatedBars channel as well"
    )
    args = parser.parse_args()
    try:
        credentials = Credentials.from_environment()
        if args.preflight:
            asyncio.run(preflight(credentials, include_updates=args.include_updates))
            return 0
        session = args.session
        opening, deadline = opening_bounds(session, minutes=args.minutes)
        if not opening - 2 * MINUTE <= datetime.now(UTC) < deadline:
            raise ValueError("The probe must start during its opening window")
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        parent = opening_archive(root, session, args.minutes)
        if _check(parent, collection=True) != parent:
            raise ValueError("The stream archive path contains a symlink")
        archive = parent / f"{FEED}-{uuid4().hex}"
        archive.mkdir(parents=True, exist_ok=False)
        return asyncio.run(
            capture(
                archive,
                session,
                opening,
                deadline,
                credentials,
                minutes=args.minutes,
                include_updates=args.include_updates,
            )
        )
    except (ValueError, MissingCredentials) as error:
        parser.error(str(error))
    except (OSError, TimeoutError, WebSocketException) as error:
        parser.error(f"Alpaca stream transport failed: {type(error).__name__}")


if __name__ == "__main__":
    raise SystemExit(main())
