"""Retain original IEX quote receipt times around the scheduled employment release."""

import argparse
import asyncio
import json
import os
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256 as hash_bytes
from importlib.metadata import version
from pathlib import Path
from statistics import median
from uuid import uuid4

from audit_employment_quote_window import RELEASE, SYMBOLS, WINDOW, anchor, summarize
from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp, usable_quote
from probe_alpaca_stream import URL, StreamError, decode_message, websocket
from quote_second_spreads import received_second_spreads
from quote_update_cadence import quote_update_cadence
from websockets.exceptions import WebSocketException

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.alpaca_status_projection import (
    StatusReceipt,
    TradingStatus,
    exchange_status_for_readiness,
)
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-release-stream-v1")
CAPTURE_START_FILE = "capture-start.json"
GRACE = timedelta(seconds=10)
START_LEAD = timedelta(seconds=90)
ATTEMPT = re.compile(r"iex-[a-f0-9]{32}")


async def retain_frame(stream, output, source="IEX"):
    raw = await stream.recv()
    received = datetime.now(UTC)
    if not isinstance(raw, str):
        raise StreamError(f"Expected a {source} text frame")
    output.write(json.dumps({"received_at": received.isoformat(), "raw": raw}) + "\n")
    output.flush()
    return decode_message(raw)


def check_subscription(messages, source="IEX", *, symbols=SYMBOLS, include_bars=False):
    if len(messages) != 1 or messages[0]["T"] != "subscription":
        raise StreamError(f"Missing the {source} quote subscription acknowledgement")
    channels = ("quotes", "bars", "updatedBars") if include_bars else ("quotes",)
    for channel in channels:
        acknowledged = messages[0].get(channel)
        if (
            not isinstance(acknowledged, list)
            or len(acknowledged) != len(symbols)
            or any(symbol not in acknowledged for symbol in symbols)
        ):
            raise StreamError(f"{source} did not acknowledge the requested symbols on {channel}")
    statuses = messages[0].get("statuses")
    return tuple(symbol for symbol in symbols if isinstance(statuses, list) and symbol in statuses)


async def subscribe(
    stream,
    credentials,
    output,
    *,
    include_status=False,
    include_lulds=False,
    source="IEX",
    symbols=SYMBOLS,
    include_bars=False,
):
    async with asyncio.timeout(10):
        if await retain_frame(stream, output, source) != [{"T": "success", "msg": "connected"}]:
            raise StreamError(f"Missing {source} connection acknowledgement")
        await stream.send(
            json.dumps({"action": "auth", "key": credentials.key, "secret": credentials.secret})
        )
        if await retain_frame(stream, output, source) != [{"T": "success", "msg": "authenticated"}]:
            raise StreamError(f"Missing {source} authentication acknowledgement")
        request = {"action": "subscribe", "quotes": symbols}
        if include_bars:
            request.update(bars=symbols, updatedBars=symbols)
        if include_status:
            request["statuses"] = symbols
        if include_lulds:
            request["lulds"] = symbols
        await stream.send(json.dumps(request))
        check_subscription(
            await retain_frame(stream, output, source),
            source,
            symbols=symbols,
            include_bars=include_bars,
        )


async def capture(attempt, credentials, *, preflight=False, include_status=False):
    mark = anchor(RELEASE)
    await capture_quote_window(
        attempt,
        credentials,
        RELEASE,
        mark - WINDOW,
        mark + WINDOW,
        preflight=preflight,
        include_status=include_status,
    )


async def capture_quote_window(
    attempt,
    credentials,
    session,
    start,
    end,
    *,
    preflight=False,
    include_status=False,
    symbols=SYMBOLS,
    include_bars=False,
    grace=GRACE,
):
    started = datetime.now(UTC)
    deadline = end + grace
    if not preflight and not start - START_LEAD <= started < start:
        raise ValueError("Start the IEX capture before the first observation minute")
    attempt.mkdir(mode=0o700, parents=True)
    mode = "preflight" if preflight else "capture"
    publish(
        attempt / CAPTURE_START_FILE,
        {
            "session_date_et": session.isoformat(),
            "feed": "iex",
            "mode": mode,
            "started_at": started.isoformat(),
        },
    )
    interruption = None
    frames = attempt / "frames.jsonl"
    with frames.open("x", encoding="utf-8") as output:
        try:
            async with websocket() as stream:
                await subscribe(
                    stream,
                    credentials,
                    output,
                    include_status=include_status,
                    symbols=symbols,
                    include_bars=include_bars,
                )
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
    finished = datetime.now(UTC)
    with frames.open("rb") as received:
        frame_count = sum(1 for _ in received)
    publish(
        attempt / "manifest.json",
        {
            "endpoint": URL,
            "feed": "iex",
            "requested_quotes": symbols,
            **(
                {"requested_bars": symbols, "requested_updated_bars": symbols}
                if include_bars
                else {}
            ),
            **({"requested_statuses": symbols} if include_status else {}),
            **({"capture_deadline_at": deadline.isoformat()} if grace != GRACE else {}),
            "session_date_et": session.isoformat(),
            "mode": mode,
            "started_at": started.isoformat(),
            "finished_at": finished.isoformat(),
            "window_start_at": start.isoformat(),
            "window_end_at": end.isoformat(),
            "websockets_version": version("websockets"),
            "interruption": interruption,
            "frame_count": frame_count,
            "frames_sha256": sha256(frames),
        },
    )


def parse_inbound(frames, started, finished, source="IEX"):
    previous = started
    for line in frames.splitlines():
        record = json.loads(line)
        received = utc(datetime.fromisoformat(record["received_at"]))
        if not previous <= received <= finished:
            raise ValueError(f"{source} frame receipt is out of order or outside the capture")
        previous = received
        yield received, record["raw"]


def qualified_quotes(
    frames, start, mark, end, *, status_rows=None, receipt_rows=None, include_second_spreads=False
):
    observed = {symbol: [] for symbol in SYMBOLS}
    visible = {symbol: [] for symbol in SYMBOLS}
    event_receipts = (
        {symbol: {"before": [], "after": []} for symbol in SYMBOLS}
        if include_second_spreads
        else None
    )
    for received, raw in frames:
        for row in decode_message(raw):
            if status_rows is not None and row["T"] == "s":
                status_rows.append(StatusReceipt("iex", received, row))
                continue
            symbol = row.get("S")
            if row["T"] != "q" or symbol not in SYMBOLS:
                raise ValueError("Unexpected message after IEX quote subscription")
            event = timestamp(row)
            if event > received:
                raise ValueError("IEX quote event is dated after receipt")
            if receipt_rows is not None and start <= received < end:
                receipt_rows[symbol].append((received, event, row))
            if start <= event < end:
                observed[symbol].append((event, row))
                if received <= (mark if event < mark else end):
                    visible[symbol].append((event, row))
                if event_receipts is not None:
                    side = "before" if event < mark else "after"
                    event_receipts[symbol][side].append((event, row, received))
    result = {
        symbol: {
            "event_window": summarize(observed[symbol], start, mark, end),
            "received_by_window_end": summarize(visible[symbol], start, mark, end),
        }
        for symbol in SYMBOLS
    }
    if event_receipts is not None:
        for symbol, rows in event_receipts.items():
            result[symbol]["received_by_event_second_end"] = {
                "before": received_second_spreads(rows["before"], start, "iex"),
                "after": received_second_spreads(rows["after"], mark, "iex"),
            }
    return result


def receipt_cadence(rows, start, end, *, include_quote_age=False):
    report = {
        **quote_update_cadence(((received, row) for received, _, row in rows), start, end),
        "quote_events_before_window": sum(
            event < start <= received < end for received, event, _ in rows
        ),
    }
    if include_quote_age:
        ages = [
            (received - event) / timedelta(milliseconds=1)
            for received, event, row in rows
            if start <= received < end and usable_quote(row)
        ]
        report["median_two_sided_quote_age_at_receipt_ms"] = (
            round(median(ages), 6) if ages else None
        )
        report["max_two_sided_quote_age_at_receipt_ms"] = round(max(ages), 6) if ages else None
    return report


def status_checkpoints(receipts, acknowledged, subscribed, mark, end, *, session=RELEASE):
    results = {}
    for symbol in SYMBOLS:
        if symbol not in acknowledged:
            results[symbol] = {"status": "subscription_unverified"}
            continue
        rows = [receipt for receipt in receipts if receipt.message.get("S") == symbol]
        checkpoints = {}
        for name, cutoff in (("at_scheduled_release", mark), ("at_window_end", end)):
            observation = (
                TradingStatus("subscription_after_cutoff")
                if subscribed > cutoff
                else exchange_status_for_readiness(
                    rows,
                    feed="iex",
                    symbol=symbol,
                    session=session,
                    subscribed_at=subscribed,
                    as_of=cutoff,
                )
            )
            checkpoints[name] = {
                "state": observation.state,
                "event_at_utc": observation.event_at.isoformat() if observation.event_at else None,
                "received_at_utc": observation.available_at.isoformat()
                if observation.available_at
                else None,
            }
        results[symbol] = {"messages_through_capture": len(rows), **checkpoints}
    return {
        "symbols": results,
        "unexpected_symbol_messages": sum(
            receipt.message.get("S") not in SYMBOLS for receipt in receipts
        ),
    }


def replay_subscription(frames, source="IEX", *, symbols=SYMBOLS, include_bars=False):
    first, second, third = frames[:3]
    if decode_message(first[1]) != [{"T": "success", "msg": "connected"}] or decode_message(
        second[1]
    ) != [{"T": "success", "msg": "authenticated"}]:
        raise StreamError(f"{source} connection history disagrees")
    return third[0], check_subscription(
        decode_message(third[1]), source, symbols=symbols, include_bars=include_bars
    )


def verify(attempt, *, include_receipt_cadence=False):
    report = verify_quote_window(
        attempt, RELEASE, anchor(RELEASE), include_receipt_cadence=include_receipt_cadence
    )
    return {**report, "scope": "premarket_iex_receipt_coverage_only"}


def verify_quote_window(
    attempt,
    session,
    mark,
    *,
    include_receipt_cadence=False,
    include_quote_age=False,
    include_second_spreads=False,
    not_before=None,
):
    manifest = json.loads(safe_path(attempt / "manifest.json").read_bytes())
    raw_frames = safe_path(attempt / "frames.jsonl").read_bytes()
    requested_statuses = manifest.get("requested_statuses", [])
    if (
        manifest["endpoint"] != URL
        or manifest["feed"] != "iex"
        or manifest["requested_quotes"] != list(SYMBOLS)
        or requested_statuses not in ([], list(SYMBOLS))
        or manifest["session_date_et"] != session.isoformat()
        or manifest["frames_sha256"] != hash_bytes(raw_frames).hexdigest()
        or manifest["mode"] not in {"preflight", "capture"}
    ):
        raise ValueError("IEX release observation provenance disagrees")
    started, finished = (
        utc(datetime.fromisoformat(manifest[key])) for key in ("started_at", "finished_at")
    )
    start, end = mark - WINDOW, mark + WINDOW
    for key, bound in (("window_start_at", start), ("window_end_at", end)):
        if key in manifest and utc(datetime.fromisoformat(manifest[key])) != bound:
            raise ValueError("IEX quote observation window disagrees with its scheduled checkpoint")
    if finished < started or (
        manifest["mode"] == "capture" and not start - START_LEAD <= started < start
    ):
        raise ValueError("IEX release observation timestamps disagree")
    if not_before is not None and started < not_before:
        raise ValueError("IEX quote capture started before its calendar receipt was bound")
    frames = list(parse_inbound(raw_frames, started, finished))
    if "frame_count" in manifest and manifest["frame_count"] != len(frames):
        raise ValueError("IEX quote observation frame count disagrees")
    subscribed, acknowledged = None, ()
    interruption = manifest["interruption"]
    if len(frames) >= 3:
        try:
            subscribed, acknowledged = replay_subscription(frames)
        except StreamError:
            if interruption is None:
                raise
    elif interruption is None:
        raise ValueError("Incomplete IEX handshake without a recorded interruption")

    report = {
        "scope": "iex_quote_window_receipt_coverage",
        "mode": manifest["mode"],
        "feed": "iex",
        "session_date_et": session.isoformat(),
        "scheduled_release_utc": mark.isoformat(),
        "subscribed_at_utc": subscribed.isoformat() if subscribed else None,
        "interruption": interruption,
        "frames_sha256": manifest["frames_sha256"],
    }
    if requested_statuses:
        report["status_subscription"] = {"acknowledged_symbols": list(acknowledged)}
    if include_receipt_cadence:
        report["receipt_cadence"] = {"status": "capture_required"}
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
        status_rows = [] if requested_statuses else None
        receipt_rows = (
            {symbol: [] for symbol in SYMBOLS}
            if include_receipt_cadence and report["transport_complete"]
            else None
        )
        report["symbols"] = (
            qualified_quotes(
                observed,
                start,
                mark,
                end,
                status_rows=status_rows,
                receipt_rows=receipt_rows,
                include_second_spreads=include_second_spreads and report["transport_complete"],
            )
            if subscribed
            else None
        )
        if status_rows is not None:
            report["status_observations"] = status_checkpoints(
                status_rows, acknowledged, subscribed, mark, end, session=session
            )
        if include_receipt_cadence:
            report["receipt_cadence"] = (
                {
                    "status": "verified",
                    "symbols": {
                        symbol: {
                            "before": receipt_cadence(
                                rows, start, mark, include_quote_age=include_quote_age
                            ),
                            "after": receipt_cadence(
                                rows, mark, end, include_quote_age=include_quote_age
                            ),
                        }
                        for symbol, rows in receipt_rows.items()
                    },
                }
                if receipt_rows is not None
                else {"status": "transport_incomplete"}
            )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "capture", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--attempt", help="Replay one named preflight or market attempt")
    parser.add_argument("--include-status", action="store_true")
    parser.add_argument("--include-receipt-cadence", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        parent = safe_path(root / ARCHIVE / RELEASE.isoformat())
        if args.mode == "verify":
            if args.include_status:
                raise ValueError("Status replay is determined by the archived subscription")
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
            if args.include_receipt_cadence:
                raise ValueError("Receipt cadence is only available in verify mode")
            attempt = parent / f"iex-{uuid4().hex}"
            asyncio.run(
                capture(
                    attempt,
                    Credentials.from_environment(),
                    preflight=args.mode == "preflight",
                    include_status=args.include_status,
                )
            )
        result = verify(safe_path(attempt), include_receipt_cadence=args.include_receipt_cadence)
        filename = "receipt-cadence.json" if args.include_receipt_cadence else "report.json"
        publish(safe_path(attempt / filename), result)
    except (*INCOMPLETE, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    print(f"IEX quote observation attempt: {attempt.name}")
    return int(not result.get("transport_complete", result["subscribed_at_utc"] is not None))


if __name__ == "__main__":
    raise SystemExit(main())
