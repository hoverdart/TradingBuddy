"""Capture Alpaca IEX opening receipts and optional post-range quotes."""

import argparse
import asyncio
import json
import os
from collections import Counter
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256 as hash_bytes
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import marker_for, publish_timed_report
from opening_transport_clock import KeepaliveConnection, transport_prefix
from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from buddycore.bars import has_completed_bar_receipt
from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256, write_json

SYMBOLS = ("XLF", "SPY")
MINUTE = timedelta(minutes=1)
CAPTURE_GRACE = timedelta(seconds=45)
FEED = "iex"
URL = "wss://stream.data.alpaca.markets/v2/iex"
ARCHIVE = Path("data/quarantine/alpaca-stream-readiness")
PROBE_MINUTES = 2
MODEL_MINUTES = 30
RESEARCH_MINUTES = 45
LIVE_CUTOFF_FILE = "live-cutoff.json"
H1_ENTRY_MINUTES = MODEL_MINUTES + 1
H1_ENTRY_CUTOFF_FILE = "h1-entry-cutoff.json"
CAPTURE_START_FILE = "capture-start.json"
QUOTE_FRAMES_FILE = "quote-frames.jsonl"
QUOTE_READER_FILE = "quote-reader-cutoff.json"
QUOTE_READER_SCOPE = "opening_quote_reader_v1"


class StreamError(ValueError):
    pass


CAPTURE_ERRORS = (StreamError, OSError, TimeoutError, WebSocketException)


def decode_message(raw, *, parse_float=None):
    try:
        if not isinstance(raw, str):
            raise StreamError("Expected a text frame from Alpaca")
        messages = json.loads(raw, parse_float=parse_float)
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


def requested_channels(include_updates, include_status=False, *, include_quotes=False):
    channels = {"bars": list(SYMBOLS)}
    if include_updates:
        channels["updatedBars"] = list(SYMBOLS)
    if include_status:
        channels["statuses"] = list(SYMBOLS)
    if include_quotes:
        channels["quotes"] = list(SYMBOLS)
    return channels


def check_subscription(messages, include_updates, include_status=False, *, include_quotes=False):
    if len(messages) != 1 or messages[0].get("T") != "subscription":
        raise StreamError("Alpaca stream did not confirm subscription")
    channels = requested_channels(include_updates, include_status, include_quotes=include_quotes)
    for channel, symbols in channels.items():
        confirmed = messages[0].get(channel)
        if (
            not isinstance(confirmed, list)
            or len(confirmed) != len(symbols)
            or any(symbol not in confirmed for symbol in symbols)
        ):
            raise StreamError(f"Alpaca did not confirm both requested symbols on {channel}")


async def subscribe(
    stream, credentials, *, include_updates=False, include_status=False, include_quotes=False
):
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
        channels = requested_channels(
            include_updates, include_status, include_quotes=include_quotes
        )
        await stream.send(json.dumps({"action": "subscribe", **channels}))
        raw, received, messages = await receive(stream)
        check_subscription(messages, include_updates, include_status, include_quotes=include_quotes)
        return {"received_at": received.isoformat(), "raw": raw}


def partition_opening_frame(messages, include_status, *, include_quotes=False):
    if include_quotes:
        messages = [message for message in messages if message["T"] != "q"]
    if not include_status:
        return messages, []
    return (
        [message for message in messages if message["T"] != "s"],
        [message for message in messages if message["T"] == "s"],
    )


def opening_observations(raw, messages, received, opening, session, *, minutes=PROBE_MINUTES):
    return [
        item
        for _, item in opening_bar_events(
            raw, messages, received, opening, session, minutes=minutes
        )
    ]


def opening_bar_events(
    raw,
    messages,
    received,
    opening,
    session,
    *,
    minutes=PROBE_MINUTES,
    include_updates=False,
    symbols=SYMBOLS,
):
    digest = hash_bytes(raw.encode()).hexdigest()
    observations = []
    allowed = ("b", "u") if include_updates else ("b",)
    for message in messages:
        if message["T"] not in allowed or message.get("S") not in symbols:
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
    return opening, opening + minutes * MINUTE + CAPTURE_GRACE


def opening_archive(root, session, minutes):
    base = root / ARCHIVE
    if minutes == MODEL_MINUTES:
        base /= "full-opening"
    elif minutes == RESEARCH_MINUTES:
        base /= f"opening-research-{RESEARCH_MINUTES}m"
    return base / session.isoformat()


def websocket(*, record_transport=False):
    return connect(
        URL,
        open_timeout=5,
        close_timeout=2,
        max_size=256 * 1024,
        create_connection=KeepaliveConnection if record_transport else None,
    )


@asynccontextmanager
async def capture_connection(connect_stream, record_failure):
    recorded = False
    try:
        async with connect_stream() as stream:
            try:
                yield stream
            except CAPTURE_ERRORS as error:
                # A closing handshake can extend past a decision cutoff.
                recorded = True
                record_failure(error)
                raise
    except CAPTURE_ERRORS as error:
        if not recorded:
            record_failure(error)
        raise


def initial_cutoff_grid(initial, opening, cutoff, minutes):
    keys = [
        (item.symbol, item.event_time)
        for item in initial
        if item.available_at <= cutoff and has_completed_bar_receipt(item)
    ]
    found = set(keys)
    expected = [
        (symbol, opening + index * MINUTE) for symbol in SYMBOLS for index in range(minutes)
    ]
    missing = [
        [symbol, stamp.isoformat()] for symbol, stamp in expected if (symbol, stamp) not in found
    ]
    return {
        "initial_bars_by_symbol": {
            symbol: sum(name == symbol for name, _ in found) for symbol in SYMBOLS
        },
        "missing_initial_bars": missing,
        "complete_initial_grid": not missing and len(keys) == len(found),
    }


@dataclass
class CutoffPrefix:
    cutoff: datetime
    transcript: bytearray = field(default_factory=bytearray)
    initial: list[MarketObservation] = field(default_factory=list)
    last_fsync: datetime | None = None
    sealed: bool = False

    def track(self, line, selected, committed_at):
        self.sealed |= committed_at > self.cutoff
        if not self.sealed:
            self.transcript.extend(line.encode("utf-8"))
            self.initial.extend(item for channel, item in selected if channel == "b")
            self.last_fsync = committed_at

    def snapshot(self, session, opening, recorded_at, minutes):
        self.sealed = True
        return {
            "session_date_et": session.isoformat(),
            "cutoff_at_utc": self.cutoff.isoformat(),
            "observed_at_utc": recorded_at.isoformat(),
            "frames_prefix_bytes": len(self.transcript),
            "frames_prefix_sha256": hash_bytes(self.transcript).hexdigest(),
            "last_prefix_fsync_return_at_utc": self.last_fsync.isoformat()
            if self.last_fsync
            else None,
            **initial_cutoff_grid(self.initial, opening, self.cutoff, minutes),
        }


def publish_h1_checkpoint(path, evidence, quote_descriptor):
    try:
        os.fsync(quote_descriptor)
        evidence["market_context"]["quote_prefix_fsync_return_at_utc"] = datetime.now(
            UTC
        ).isoformat()
    finally:
        os.close(quote_descriptor)
    publish_timed_report(path, evidence)


async def capture(
    archive,
    session,
    opening,
    deadline,
    credentials,
    *,
    minutes=PROBE_MINUTES,
    include_updates=False,
    include_status=False,
    include_quotes=False,
    record_frame_commits=False,
    record_quote_frame_commits=False,
    record_h1_entry_cutoff=False,
):
    frames = archive / "frames.jsonl"
    quote_frames = archive / QUOTE_FRAMES_FILE
    started = datetime.now(UTC)
    if minutes == RESEARCH_MINUTES and not include_quotes:
        raise ValueError("The 45-minute research capture requires quotes")
    if record_quote_frame_commits and (minutes != PROBE_MINUTES or not include_quotes):
        raise ValueError("Quote frame commits require the two-minute quote capture")
    if record_h1_entry_cutoff and (
        minutes != RESEARCH_MINUTES
        or not (record_frame_commits and include_updates and include_status)
    ):
        raise ValueError(
            "H1 cutoff evidence requires the 45-minute capture with commits and status"
        )
    if minutes in (MODEL_MINUTES, RESEARCH_MINUTES):
        write_json(
            archive / CAPTURE_START_FILE,
            {
                "session_date_et": session.isoformat(),
                "feed": FEED,
                "started_at": started.isoformat(),
            },
        )
    subscriptions, interruptions, arrivals, revisions = [], [], [], []
    early = False
    status_interruptions = []
    transport_epochs = []
    checkpoint_minutes = H1_ENTRY_MINUTES if record_h1_entry_cutoff else MODEL_MINUTES
    model_checkpoint = minutes == MODEL_MINUTES
    checkpoint = (
        CutoffPrefix(opening + checkpoint_minutes * MINUTE)
        if model_checkpoint or record_h1_entry_cutoff
        else None
    )
    checkpoint_path = archive / (
        H1_ENTRY_CUTOFF_FILE if record_h1_entry_cutoff else LIVE_CUTOFF_FILE
    )
    publication = None
    complete_grid_commit = None
    committed_bytes = 0
    frame_commits = []
    quote_frame_count = 0
    h1_quote_prefix_bytes = 0
    h1_quote_prefix = hash_bytes()
    quote_committed_bytes = 0
    quote_frame_commits = []
    expected_count = minutes * len(SYMBOLS)

    def observe_cutoff(now):
        nonlocal publication
        if checkpoint is not None and publication is None and checkpoint.cutoff <= now <= deadline:
            evidence = checkpoint.snapshot(session, opening, now, checkpoint_minutes)
            if record_h1_entry_cutoff:
                boundary = checkpoint.cutoff.isoformat()
                evidence["market_context"] = {
                    "subscription_frames": [
                        item for item in subscriptions if item["received_at"] <= boundary
                    ],
                    "status_interruptions_at": [
                        item for item in status_interruptions if item <= boundary
                    ],
                    "quote_prefix_bytes": h1_quote_prefix_bytes,
                    "quote_prefix_sha256": h1_quote_prefix.hexdigest(),
                    "quote_frame_count": quote_frame_count,
                    "quote_subscription_in_frames": True,
                    "transport_epochs": transport_prefix(transport_epochs, checkpoint.cutoff),
                }
                quotes.flush()
                # Keep the prefix's file open for the sync even if capture finishes first.
                descriptor = os.dup(quotes.fileno())
                publish = asyncio.to_thread(
                    publish_h1_checkpoint, checkpoint_path, evidence, descriptor
                )
            else:
                publish = asyncio.to_thread(write_json, checkpoint_path, evidence)
            publication = asyncio.create_task(publish)

    def record_failure(error):
        if include_status:
            status_interruptions.append(datetime.now(UTC).isoformat())
        interruptions.append(str(error) if isinstance(error, StreamError) else type(error).__name__)

    def connect_stream():
        return websocket(record_transport=True) if record_h1_entry_cutoff else websocket()

    quote_sink = (
        quote_frames.open("x", encoding="utf-8", buffering=256 * 1024)
        if include_quotes
        else nullcontext()
    )
    with quote_sink as quotes, frames.open("x", encoding="utf-8") as output:
        for _ in range(2):
            now = datetime.now(UTC)
            if now >= deadline:
                break
            observe_cutoff(now)
            try:
                async with capture_connection(connect_stream, record_failure) as stream:
                    subscriptions.append(
                        await subscribe(
                            stream,
                            credentials,
                            include_updates=include_updates,
                            include_status=include_status,
                            include_quotes=include_quotes,
                        )
                    )
                    if record_h1_entry_cutoff:
                        stream.keepalive_samples = []
                        transport_epochs.append(
                            {
                                "subscription_at_utc": subscriptions[-1]["received_at"],
                                "samples": stream.keepalive_samples,
                            }
                        )
                    while (now := datetime.now(UTC)) < deadline:
                        observe_cutoff(now)
                        waiting_for_cutoff = checkpoint is not None and publication is None
                        next_deadline = checkpoint.cutoff if waiting_for_cutoff else deadline
                        capture_timeout = asyncio.timeout((next_deadline - now).total_seconds())
                        try:
                            async with capture_timeout:
                                raw, received, messages = await receive(stream)
                        except TimeoutError:
                            if not capture_timeout.expired():
                                raise
                            if waiting_for_cutoff:
                                continue
                            break
                        if received > deadline:
                            break
                        observe_cutoff(received)
                        bar_messages, statuses = partition_opening_frame(
                            messages, include_status, include_quotes=include_quotes
                        )
                        selected = opening_bar_events(
                            raw,
                            bar_messages,
                            received,
                            opening,
                            session,
                            minutes=minutes,
                            include_updates=include_updates,
                        )
                        has_quotes = quotes is not None and any(row["T"] == "q" for row in messages)
                        if not (selected or statuses or has_quotes):
                            continue
                        envelope = {"received_at": received.isoformat(), "raw": raw}
                        if has_quotes and record_h1_entry_cutoff:
                            envelope["subscription_at_utc"] = subscriptions[-1]["received_at"]
                        line = json.dumps(envelope) + "\n"
                        if has_quotes:
                            quotes.write(line)
                            quote_frame_count += 1
                            if record_h1_entry_cutoff and publication is None:
                                encoded = line.encode("utf-8")
                                h1_quote_prefix_bytes += len(encoded)
                                h1_quote_prefix.update(encoded)
                            if record_quote_frame_commits:
                                quotes.flush()
                                os.fsync(quotes.fileno())
                                quote_committed_at = datetime.now(UTC)
                                quote_committed_bytes += len(line.encode("utf-8"))
                                quote_frame_commits.append(
                                    {
                                        "frames_prefix_bytes": quote_committed_bytes,
                                        "committed_at_utc": quote_committed_at.isoformat(),
                                    }
                                )
                            if record_h1_entry_cutoff and (
                                checkpoint.cutoff <= received <= checkpoint.cutoff + CAPTURE_GRACE
                            ):
                                quotes.flush()
                        if not (selected or statuses):
                            continue
                        output.write(line)
                        output.flush()
                        os.fsync(output.fileno())
                        if checkpoint is not None or record_frame_commits:
                            committed_at = datetime.now(UTC)
                            committed_bytes += len(line.encode("utf-8"))
                            if record_frame_commits:
                                frame_commits.append(
                                    {
                                        "frames_prefix_bytes": committed_bytes,
                                        "committed_at_utc": committed_at.isoformat(),
                                    }
                                )
                            if checkpoint is not None and publication is None:
                                checkpoint.track(line, selected, committed_at)
                        for channel, item in selected:
                            if channel == "b":
                                arrivals.append(arrival_record(item))
                                early |= not has_completed_bar_receipt(item)
                            else:
                                revisions.append(arrival_record(item))
                        if (
                            model_checkpoint
                            and complete_grid_commit is None
                            and len(arrivals) == expected_count
                            and len({(row["symbol"], row["event_time"]) for row in arrivals})
                            == expected_count
                            and not early
                        ):
                            complete_grid_commit = {
                                "committed_at_utc": committed_at.isoformat(),
                                "frames_prefix_bytes": committed_bytes,
                            }
                break
            except StreamError:
                break
            except (OSError, TimeoutError, WebSocketException):
                continue
        if interruptions:
            observe_cutoff(datetime.now(UTC))
        if quotes is not None:
            quotes.flush()
            os.fsync(quotes.fileno())
    publication_error = None
    if publication is not None:
        try:
            await publication
        except (OSError, ValueError) as error:
            if not record_h1_entry_cutoff:
                raise
            publication_error = str(error)
    h1_published = record_h1_entry_cutoff and publication is not None and publication_error is None
    counts = Counter((item["symbol"], item["event_time"]) for item in arrivals)
    expected = [
        (symbol, (opening + i * MINUTE).isoformat()) for symbol in SYMBOLS for i in range(minutes)
    ]
    missing = [item for item in expected if counts[item] == 0]
    duplicates = [item for item in expected if counts[item] > 1]
    reader_receipt = archive / QUOTE_READER_FILE
    reader_digest = None
    if record_quote_frame_commits:
        try:
            if _check(reader_receipt, collection=True) == reader_receipt:
                reader_digest = sha256(reader_receipt)
        except (OSError, ValueError):
            pass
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
            "subscription": requested_channels(
                include_updates, include_status, include_quotes=include_quotes
            ),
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
            **({"status_interruptions_at": status_interruptions} if status_interruptions else {}),
            "record_count": len(arrivals),
            "missing": missing,
            "duplicates": duplicates,
            "bar_before_end": early,
            "arrivals": arrivals,
            "frames_sha256": sha256(frames),
            **({"frame_commits": frame_commits} if record_frame_commits else {}),
            **(
                {
                    "quote_frame_commits": quote_frame_commits,
                    "quote_reader_sha256": reader_digest,
                }
                if record_quote_frame_commits
                else {}
            ),
            **(
                {
                    "live_cutoff_sha256": sha256(checkpoint_path) if publication else None,
                    "first_complete_grid_commit": complete_grid_commit,
                }
                if model_checkpoint
                else {}
            ),
            **(
                {
                    "h1_entry_cutoff_sha256": sha256(checkpoint_path) if h1_published else None,
                    "h1_entry_publication_sha256": sha256(marker_for(checkpoint_path))
                    if h1_published
                    else None,
                    "h1_transport_epochs": transport_epochs,
                    **(
                        {"h1_entry_publication_error": publication_error}
                        if publication_error
                        else {}
                    ),
                }
                if record_h1_entry_cutoff
                else {}
            ),
            **(
                {"subscription_frames": subscriptions}
                if include_updates or include_status or include_quotes
                else {}
            ),
            **({"revision_arrivals": revisions} if include_updates else {}),
            **(
                {
                    "quote_frames_sha256": sha256(quote_frames),
                    "quote_frame_count": quote_frame_count,
                }
                if include_quotes
                else {}
            ),
        },
    )
    print(f"{len(expected) - len(missing)}/{len(expected)} opening bars observed")
    print(f"Readiness receipt: {archive / 'manifest.json'}")
    if minutes == RESEARCH_MINUTES:
        continuous_quotes = (
            len(subscriptions) == 1
            and datetime.fromisoformat(subscription_times[0]) <= opening
            and not interruptions
            and finished >= deadline
        )
        return int(not continuous_quotes)
    return int(not passed)


async def preflight(
    credentials, *, include_updates=False, include_status=False, include_quotes=False
):
    async with websocket() as stream:
        ack = await subscribe(
            stream,
            credentials,
            include_updates=include_updates,
            include_status=include_status,
            include_quotes=include_quotes,
        )
    channels = ", ".join(
        requested_channels(include_updates, include_status, include_quotes=include_quotes)
    )
    print(f"Alpaca confirmed the IEX channels for XLF and SPY: {channels}")
    if include_status:
        print(json.dumps(ack, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--preflight", action="store_true")
    parser.add_argument(
        "--minutes",
        type=int,
        choices=(PROBE_MINUTES, MODEL_MINUTES, RESEARCH_MINUTES),
        default=PROBE_MINUTES,
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--include-updates", action="store_true", help="Capture the updatedBars channel as well"
    )
    parser.add_argument("--include-status", action="store_true")
    parser.add_argument("--include-quotes", action="store_true")
    parser.add_argument("--record-frame-commits", action="store_true")
    parser.add_argument("--record-quote-frame-commits", action="store_true")
    parser.add_argument("--record-h1-entry-cutoff", action="store_true")
    args = parser.parse_args()
    if args.preflight and args.record_frame_commits:
        parser.error("--record-frame-commits requires a capture session")
    if args.record_quote_frame_commits and (
        args.preflight or args.minutes != PROBE_MINUTES or not args.include_quotes
    ):
        parser.error("--record-quote-frame-commits requires --session --minutes 2 --include-quotes")
    if args.record_h1_entry_cutoff and (
        args.preflight
        or args.minutes != RESEARCH_MINUTES
        or not (args.record_frame_commits and args.include_updates and args.include_status)
    ):
        parser.error(
            "--record-h1-entry-cutoff requires --session --minutes 45 --record-frame-commits "
            "--include-updates --include-status"
        )
    if args.minutes == RESEARCH_MINUTES and (args.preflight or not args.include_quotes):
        parser.error("--minutes 45 requires --session and --include-quotes")
    try:
        credentials = Credentials.from_environment()
        if args.preflight:
            asyncio.run(
                preflight(
                    credentials,
                    include_updates=args.include_updates,
                    include_status=args.include_status,
                    include_quotes=args.include_quotes,
                )
            )
            return 0
        session = args.session
        opening, deadline = opening_bounds(session, minutes=args.minutes)
        latest_start = opening if args.minutes == RESEARCH_MINUTES else deadline
        if not opening - 2 * MINUTE <= datetime.now(UTC) < latest_start:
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
                include_status=args.include_status,
                include_quotes=args.include_quotes,
                record_frame_commits=args.record_frame_commits,
                record_quote_frame_commits=args.record_quote_frame_commits,
                record_h1_entry_cutoff=args.record_h1_entry_cutoff,
            )
        )
    except (ValueError, MissingCredentials) as error:
        parser.error(str(error))
    except (OSError, TimeoutError, WebSocketException) as error:
        parser.error(f"Alpaca stream transport failed: {type(error).__name__}")


if __name__ == "__main__":
    raise SystemExit(main())
