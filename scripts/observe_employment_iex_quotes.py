"""Retain original IEX quote receipt times around the scheduled employment release."""

import argparse
import asyncio
import json
import os
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256 as hash_bytes
from pathlib import Path
from uuid import uuid4

from audit_employment_quote_window import RELEASE, SYMBOLS, WINDOW, anchor, summarize
from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from probe_alpaca_stream import URL, StreamError, decode_message, websocket
from websockets.exceptions import WebSocketException

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-release-stream-v1")
GRACE = timedelta(seconds=10)
START_LEAD = timedelta(seconds=90)
ATTEMPT = re.compile(r"iex-[a-f0-9]{32}")


async def retain_frame(stream, output):
    raw = await stream.recv()
    received = datetime.now(UTC)
    if not isinstance(raw, str):
        raise StreamError("Expected an IEX text frame")
    output.write(json.dumps({"received_at": received.isoformat(), "raw": raw}) + "\n")
    output.flush()
    return decode_message(raw)


def check_subscription(messages):
    if len(messages) != 1 or messages[0]["T"] != "subscription":
        raise StreamError("Missing the IEX quote subscription acknowledgement")
    quotes = messages[0].get("quotes")
    if (
        not isinstance(quotes, list)
        or len(quotes) != len(SYMBOLS)
        or any(symbol not in quotes for symbol in SYMBOLS)
    ):
        raise StreamError("IEX did not acknowledge both requested quote symbols")


async def subscribe(stream, credentials, output):
    async with asyncio.timeout(10):
        if await retain_frame(stream, output) != [{"T": "success", "msg": "connected"}]:
            raise StreamError("Missing IEX connection acknowledgement")
        await stream.send(
            json.dumps({"action": "auth", "key": credentials.key, "secret": credentials.secret})
        )
        if await retain_frame(stream, output) != [{"T": "success", "msg": "authenticated"}]:
            raise StreamError("Missing IEX authentication acknowledgement")
        await stream.send(json.dumps({"action": "subscribe", "quotes": SYMBOLS}))
        check_subscription(await retain_frame(stream, output))


async def capture(attempt, credentials, *, preflight=False):
    started = datetime.now(UTC)
    start, end = anchor(RELEASE) - WINDOW, anchor(RELEASE) + WINDOW
    deadline = end + GRACE
    if not preflight and not start - START_LEAD <= started < start:
        raise ValueError("Start the IEX capture before the first observation minute")
    attempt.mkdir(mode=0o700, parents=True)
    interruption = None
    frames = attempt / "frames.jsonl"
    with frames.open("x", encoding="utf-8") as output:
        try:
            async with websocket() as stream:
                await subscribe(stream, credentials, output)
                if not preflight:
                    expires = asyncio.timeout(
                        max(0, (deadline - datetime.now(UTC)).total_seconds())
                    )
                    try:
                        async with expires:
                            while datetime.now(UTC) < deadline:
                                await retain_frame(stream, output)
                    except TimeoutError:
                        if not expires.expired():
                            raise
        except StreamError as error:
            interruption = str(error)
        except (OSError, TimeoutError, WebSocketException) as error:
            interruption = type(error).__name__
        output.flush()
        os.fsync(output.fileno())
    publish(
        attempt / "manifest.json",
        {
            "endpoint": URL,
            "feed": "iex",
            "requested_quotes": SYMBOLS,
            "session_date_et": RELEASE.isoformat(),
            "mode": "preflight" if preflight else "capture",
            "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "interruption": interruption,
            "frames_sha256": sha256(frames),
        },
    )


def parse_inbound(frames, started, finished):
    previous = started
    for line in frames.splitlines():
        record = json.loads(line)
        received = utc(datetime.fromisoformat(record["received_at"]))
        if not previous <= received <= finished:
            raise ValueError("IEX frame receipt is out of order or outside the capture")
        previous = received
        yield received, record["raw"]


def qualified_quotes(frames, start, mark, end):
    observed = {symbol: [] for symbol in SYMBOLS}
    visible = {symbol: [] for symbol in SYMBOLS}
    for received, raw in frames:
        for row in decode_message(raw):
            symbol = row.get("S")
            if row["T"] != "q" or symbol not in SYMBOLS:
                raise ValueError("Unexpected message after IEX quote subscription")
            event = timestamp(row)
            if event > received:
                raise ValueError("IEX quote event is dated after receipt")
            if start <= event < end:
                observed[symbol].append((event, row))
                if received <= (mark if event < mark else end):
                    visible[symbol].append((event, row))
    return {
        symbol: {
            "event_window": summarize(observed[symbol], start, mark, end),
            "received_by_window_end": summarize(visible[symbol], start, mark, end),
        }
        for symbol in SYMBOLS
    }


def replay_subscription(frames):
    first, second, third = frames[:3]
    if decode_message(first[1]) != [{"T": "success", "msg": "connected"}] or decode_message(
        second[1]
    ) != [{"T": "success", "msg": "authenticated"}]:
        raise StreamError("IEX connection history disagrees")
    check_subscription(decode_message(third[1]))
    return third[0]


def verify(attempt):
    manifest = json.loads(safe_path(attempt / "manifest.json").read_bytes())
    raw_frames = safe_path(attempt / "frames.jsonl").read_bytes()
    if (
        manifest["endpoint"] != URL
        or manifest["feed"] != "iex"
        or manifest["requested_quotes"] != list(SYMBOLS)
        or manifest["session_date_et"] != RELEASE.isoformat()
        or manifest["frames_sha256"] != hash_bytes(raw_frames).hexdigest()
        or manifest["mode"] not in {"preflight", "capture"}
    ):
        raise ValueError("IEX release observation provenance disagrees")
    started, finished = (
        utc(datetime.fromisoformat(manifest[key])) for key in ("started_at", "finished_at")
    )
    mark = anchor(RELEASE)
    start, end = mark - WINDOW, mark + WINDOW
    if finished < started or (
        manifest["mode"] == "capture" and not start - START_LEAD <= started < start
    ):
        raise ValueError("IEX release observation timestamps disagree")
    frames = list(parse_inbound(raw_frames, started, finished))
    subscribed = None
    interruption = manifest["interruption"]
    if len(frames) >= 3:
        try:
            subscribed = replay_subscription(frames)
        except StreamError:
            if interruption is None:
                raise
    elif interruption is None:
        raise ValueError("Incomplete IEX handshake without a recorded interruption")

    report = {
        "scope": "premarket_iex_receipt_coverage_only",
        "mode": manifest["mode"],
        "feed": "iex",
        "session_date_et": RELEASE.isoformat(),
        "scheduled_release_utc": mark.isoformat(),
        "subscribed_at_utc": subscribed.isoformat() if subscribed else None,
        "interruption": interruption,
        "frames_sha256": manifest["frames_sha256"],
    }
    if manifest["mode"] == "capture":
        deadline = end + GRACE
        report["transport_complete"] = (
            subscribed is not None
            and subscribed <= start
            and finished >= deadline
            and not interruption
        )
        quotes = frames[3:]
        if subscribed and quotes and interruption is not None:
            try:
                decode_message(quotes[-1][1])
            except StreamError as error:
                if str(error) == interruption:
                    quotes.pop()
                else:
                    raise
        observed = (frame for frame in quotes if frame[0] <= deadline)
        report["symbols"] = qualified_quotes(observed, start, mark, end) if subscribed else None
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "capture", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--attempt", help="Replay one named preflight or market attempt")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        parent = safe_path(root / ARCHIVE / RELEASE.isoformat())
        if args.mode == "verify":
            if args.attempt and not ATTEMPT.fullmatch(args.attempt):
                raise ValueError("Expected an IEX attempt identifier")
            paths = [path for path in parent.iterdir() if ATTEMPT.fullmatch(path.name)]
            if args.attempt:
                paths = [path for path in paths if path.name == args.attempt]
            if len(paths) != 1:
                raise ValueError("Specify exactly one IEX observation attempt")
            (attempt,) = paths
        else:
            if args.attempt:
                raise ValueError("An attempt identifier is only used when verifying")
            attempt = parent / f"iex-{uuid4().hex}"
            asyncio.run(
                capture(attempt, Credentials.from_environment(), preflight=args.mode == "preflight")
            )
        result = verify(safe_path(attempt))
        publish(safe_path(attempt / "report.json"), result)
    except (*INCOMPLETE, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    print(f"IEX quote observation attempt: {attempt.name}")
    return int(not result.get("transport_complete", result["subscribed_at_utc"] is not None))


if __name__ == "__main__":
    raise SystemExit(main())
