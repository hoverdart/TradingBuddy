"""Observe whether Alpaca IEX delivers initial status around the IEX premarket open."""

import argparse
import asyncio
import json
import os
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp
from zoneinfo import ZoneInfo

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, now_utc, publish_timed_report, read_timed_report
from probe_alpaca_stream import (
    FEED,
    SYMBOLS,
    URL,
    Credentials,
    StreamError,
    check_subscription,
    decode_message,
    opening_bounds,
    receive,
    subscribe,
    websocket,
)
from public_http_receipt import stamp
from verify_alpaca_stream import safe_read
from websockets.exceptions import WebSocketException

from tradingbuddy.data.alpaca import MissingCredentials
from tradingbuddy.data.snapshots import write_json
from tradingbuddy.research.alpaca_status_projection import StatusReceipt, visible_trading_status

ARCHIVE = Path("data/quarantine/iex-premarket-status-v1")
EASTERN = ZoneInfo("America/New_York")
SCOPE = "alpaca_iex_premarket_status_probe_v1"


def observation_window(session):
    opening_bounds(session)  # Require an exchange session.
    return tuple(
        datetime.combine(session, local, EASTERN).astimezone(UTC)
        for local in (time(7, 20), time(8, 5))
    )


async def capture(archive, session, started, deadline, credentials, *, preflight):
    subscription = None
    interruption = None
    deliveries = 0
    frames_path = archive / "status-frames.jsonl"
    digest = sha256()
    with frames_path.open("xb") as frames:
        try:
            async with websocket() as stream:
                subscription = await subscribe(stream, credentials, include_status=True)
                while (remaining := deadline - now_utc()) > timedelta(0):
                    timeout = asyncio.timeout(remaining.total_seconds())
                    try:
                        async with timeout:
                            raw, received, messages = await receive(stream)
                    except TimeoutError:
                        if timeout.expired():
                            break
                        raise
                    if received > deadline:
                        break
                    if not any(row.get("T") == "s" for row in messages):
                        continue
                    line = (
                        json.dumps({"received_at_utc": received.isoformat(), "raw": raw}) + "\n"
                    ).encode()
                    frames.write(line)
                    digest.update(line)
                    deliveries += 1
        except (OSError, StreamError, TimeoutError, WebSocketException) as error:
            interruption = type(error).__name__
        finally:
            frames.flush()
            os.fsync(frames.fileno())
    finished = now_utc()
    write_json(
        archive / "manifest.json",
        {
            "scope": SCOPE,
            "feed": FEED,
            "endpoint": URL,
            "session_date_et": session.isoformat(),
            "preflight": preflight,
            "started_at_utc": started.isoformat(),
            "finished_at_utc": finished.isoformat(),
            "deadline_utc": deadline.isoformat(),
            "subscription": subscription,
            "interruption": interruption,
            "status_frames_count": deliveries,
            "status_frames_sha256": digest.hexdigest(),
        },
    )


def audit(archive, as_of):
    manifest = safe_read(archive / "manifest.json")
    info = json.loads(manifest)
    started, finished, deadline = (
        stamp(info[key]) for key in ("started_at_utc", "finished_at_utc", "deadline_utc")
    )
    if finished > as_of:
        return {"status": "capture_not_yet_available"}
    session = date.fromisoformat(info["session_date_et"])
    if (
        (info["scope"], info["feed"], info["endpoint"]) != (SCOPE, FEED, URL)
        or type(info["preflight"]) is not bool
        or started.astimezone(EASTERN).date() != session
        or started > min(deadline, finished)
    ):
        raise ValueError("IEX premarket capture scope or clock disagrees")
    if not info["preflight"]:
        opening, expected_deadline = observation_window(session)
        if not (
            opening <= started < opening + timedelta(minutes=1) and deadline == expected_deadline
        ):
            raise ValueError("IEX premarket capture is outside the scheduled window")
    frames = safe_read(archive / "status-frames.jsonl")
    if sha256(frames).hexdigest() != info["status_frames_sha256"]:
        raise ValueError("IEX premarket status frame digest disagrees")
    lines = frames.splitlines(keepends=True)
    if len(lines) != info["status_frames_count"]:
        raise ValueError("IEX premarket status frame count disagrees")
    subscription = info["subscription"]
    receipts = []
    if subscription is not None:
        subscribed = stamp(subscription["received_at"])
        check_subscription(decode_message(subscription["raw"]), False, True)
        if not started <= subscribed <= min(finished, deadline):
            raise ValueError("IEX premarket subscription clock disagrees")
        previous = subscribed
        for line in lines:
            envelope = json.loads(line)
            received = stamp(envelope["received_at_utc"])
            if not line.endswith(b"\n") or not previous <= received <= min(deadline, finished):
                raise ValueError("IEX premarket status frame is incomplete or out of order")
            previous = received
            rows = [row for row in decode_message(envelope["raw"]) if row.get("T") == "s"]
            if not rows or any(row.get("S") not in SYMBOLS for row in rows):
                raise ValueError("IEX premarket frame contains unexpected status evidence")
            receipts.extend(StatusReceipt(FEED, pd.Timestamp(received), row) for row in rows)
    elif lines:
        raise ValueError("IEX premarket status frames require a subscription receipt")

    complete = subscription is not None and not info["interruption"] and finished >= deadline
    results = {}
    for symbol in SYMBOLS:
        selected = [row for row in receipts if row.message["S"] == symbol]
        summary = {"status_codes": dict(Counter(row.message["sc"] for row in selected))}
        if subscription is not None:
            projected = visible_trading_status(
                selected,
                feed=FEED,
                symbol=symbol,
                session=session,
                subscribed_at=pd.Timestamp(subscribed),
                as_of=pd.Timestamp(min(finished, deadline)),
            )
            summary.update(
                state=projected.state if complete else "capture_incomplete",
                latest_status_available_at_utc=projected.available_at.isoformat()
                if projected.available_at is not None
                else None,
            )
        results[symbol] = summary
    return {
        "scope": SCOPE,
        "status": "observed" if complete else "capture_incomplete",
        "purpose": "premarket_status_on_this_subscription_only",
        "session_date_et": session.isoformat(),
        "preflight": info["preflight"],
        "subscription_acknowledged": subscription is not None,
        "interruption": info["interruption"],
        "manifest_sha256": sha256(manifest).hexdigest(),
        "status_frames_sha256": info["status_frames_sha256"],
        "symbols": results,
    }


def view(root, session, as_of, cutoff):
    directory = checked(root / ARCHIVE / session.isoformat())
    observations = []
    for folder in sorted(directory.glob("*")):
        if not folder.is_dir():
            continue
        saved = read_timed_report(folder / "status-observation.json", as_of)
        if saved is None:
            continue
        raw, published = saved
        result = json.loads(raw)
        if result.get("session_date_et") != session.isoformat() or result != audit(
            folder, published
        ):
            raise ValueError("Premarket status report disagrees with its captured frames")
        if result["preflight"]:
            continue
        observations.append((result, raw, published))
    if not observations:
        return {"status": "not_observed"}
    if len(observations) != 1:
        raise ValueError("Multiple published premarket status observations")
    ((result, raw, published),) = observations
    binding = {
        "receipt_sha256": sha256(raw).hexdigest(),
        "published_at_utc": published.isoformat(),
    }
    if published > cutoff:
        return {"status": "published_after_cutoff", **binding}
    return {**result, **binding}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--audit", type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        now = now_utc()
        if args.audit:
            result = audit(checked(args.audit), now)
        else:
            session = args.session or now.astimezone(EASTERN).date()
            if args.preflight:
                deadline = now + timedelta(seconds=15)
            else:
                start, deadline = observation_window(session)
                if not start <= now < start + timedelta(minutes=1):
                    print(json.dumps({"status": "outside_observer_start_window"}))
                    return 0
            credentials = Credentials.from_environment()
            root = checked(args.root)
            if not root.is_dir():
                raise ValueError("Expected an existing private archive root")
            parent = checked(root / ARCHIVE / session.isoformat())
            parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            folder = Path(mkdtemp(prefix=f"{now:%Y%m%dT%H%M%S%fZ}-", dir=parent))
            asyncio.run(
                capture(folder, session, now, deadline, credentials, preflight=args.preflight)
            )
            result = audit(folder, now_utc())
            publish_timed_report(folder / "status-observation.json", result)
            result = {**result, "capture": folder.name}
    except (KeyError, MissingCredentials, OSError, TypeError, ValueError) as error:
        parser.exit(3, f"IEX premarket observation unavailable: {error}\n")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "observed" else 3


if __name__ == "__main__":
    raise SystemExit(main())
