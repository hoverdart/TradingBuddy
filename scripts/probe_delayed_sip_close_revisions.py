"""Observe post-close revision delivery on a bounded delayed-SIP connection."""

import argparse
import asyncio
import json
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import probe_delayed_sip_trades as stream
from check_forward_coverage import DEFAULT_ROOT
from probe_alpaca_stream import decode_message
from probe_sector_quote_clock import checked_path
from verify_alpaca_stream import parse_utc, safe_read
from websockets.exceptions import WebSocketException

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256 as file_sha256
from tradingbuddy.research.alpaca_trade_window import (
    NEW_YORK,
    trade_amounts,
    trade_id,
    utc_timestamp,
)
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/alpaca-delayed-sip-close-revisions-v1")
LEAD = timedelta(minutes=2)


def bounds(session):
    calendar = schedule(str(session), str(session))
    if len(calendar) != 1:
        raise ValueError("Expected an exchange session for the revision probe")
    opening, close = calendar.open.iloc[0], calendar.close.iloc[0]
    if close - opening != timedelta(minutes=390):
        raise ValueError("The post-close revision profile requires a regular-length session")
    start = close.to_pydatetime() + timedelta(minutes=4)
    return start, start + timedelta(minutes=14)


async def capture(attempt, session, credentials):
    start, end = bounds(session)
    started = datetime.now(UTC)
    if not start + stream.DELAY - LEAD <= started < start + stream.DELAY:
        raise ValueError("Start before the declared delayed receipt window")
    deadline = end + stream.DELAY + stream.CAPTURE_GRACE
    frames = checked_path(attempt / "frames.jsonl")
    subscription, interruption = await stream.capture_frames(frames, deadline, credentials)
    publish(
        checked_path(attempt / "manifest.json"),
        {
            "session_date_et": str(session),
            "provider": stream.URL,
            "feed": stream.FEED,
            "requested_trades": list(stream.SYMBOLS),
            "event_start_utc": start.isoformat(),
            "event_end_utc": end.isoformat(),
            "started_at_utc": started.isoformat(),
            "finished_at_utc": datetime.now(UTC).isoformat(),
            "websockets_version": version("websockets"),
            "subscription": subscription,
            "interruption": interruption,
            "frames_sha256": file_sha256(frames),
        },
    )


def revision_identity(message, originals, event, received, session):
    kind, symbol, venue = (message[field] for field in ("T", "S", "x"))
    correction = kind == "c"
    identifier = trade_id(message, "oi" if correction else "i")
    old_amounts = trade_amounts(message, prefix="o" if correction else "")
    if correction:
        trade_id(message, "ci")
        trade_amounts(message, prefix="c")
        conditions = tuple(message["oc"])
        action = "correction"
    else:
        action = {"C": "cancel", "E": "error"}.get(message["a"])
        if action is None:
            raise ValueError("Unsupported delayed SIP cancel/error action")
        conditions = None
    original_clock, original_receipt = None, None
    candidates = originals.get((symbol, venue, identifier), {})
    if event.tz_convert(NEW_YORK).date() != session:
        status = "revision_timestamp_on_another_date"
    elif len(candidates) > 1:
        status = "conflicting_prior_trade_messages"
    elif candidates:
        (((stamp, amounts, terms), first),) = candidates.items()
        if amounts == old_amounts and (conditions is None or terms == conditions):
            status = "matched_prior_trade_message"
            original_clock, original_receipt = stamp.isoformat(), first.isoformat()
        else:
            status = "different_prior_trade_terms"
    else:
        status = "no_prior_trade_message"
    return {
        "symbol": symbol,
        "venue": venue,
        "revision": action,
        "referenced_trade_id": identifier,
        "provider_message_at_utc": event.isoformat(),
        "received_at_utc": received.isoformat(),
        "original_match_status": status,
        "matched_trade_event_at_utc": original_clock,
        "matched_trade_received_at_utc": original_receipt,
    }


def inspect_frames(frames, session, start, end, subscribed, finished, deadline):
    cutoff = end + stream.DELAY
    delay_start = start + stream.DELAY
    counts = {symbol: Counter() for symbol in stream.SYMBOLS}
    results = []
    originals = defaultdict(dict)
    previous = subscribed
    for line in frames.splitlines():
        frame = json.loads(line)
        received = parse_utc(frame["received_at"])
        if previous is None or not previous <= received <= min(finished, deadline):
            raise ValueError("Delayed SIP frame receipt is outside the observed connection")
        previous = received
        for message in decode_message(frame["raw"], parse_float=Decimal):
            kind, symbol, venue = (message[field] for field in ("T", "S", "x"))
            event = utc_timestamp(message["t"])
            if (
                kind not in {"t", "c", "x"}
                or symbol not in counts
                or message["z"] != "B"
                or not isinstance(venue, str)
                or not venue
                or event > received
            ):
                raise ValueError("Unexpected delayed SIP message or provider clock")
            counts[symbol][kind] += 1
            if kind == "t":
                if start <= event < end and received <= cutoff:
                    counts[symbol]["trades_in_window_by_delayed_cutoff"] += 1
                if event.tz_convert(NEW_YORK).date() == session:
                    key = (symbol, venue, trade_id(message, "i"))
                    terms = (event, trade_amounts(message), tuple(message["c"]))
                    originals[key].setdefault(terms, received)
            else:
                result = revision_identity(message, originals, event, received, session)
                results.append(
                    {
                        **result,
                        "received_in_declared_window": delay_start <= received <= cutoff,
                    }
                )
    return {symbol: dict(counts[symbol]) for symbol in stream.SYMBOLS}, results


def verify(attempt, *, as_of=None):
    raw_manifest = safe_read(checked_path(attempt / "manifest.json"))
    manifest = json.loads(raw_manifest)
    session = date.fromisoformat(manifest["session_date_et"])
    start, end = bounds(session)
    started = parse_utc(manifest["started_at_utc"])
    finished = parse_utc(manifest["finished_at_utc"])
    deadline = end + stream.DELAY + stream.CAPTURE_GRACE
    report = {
        "scope": "delayed_sip_post_close_revision_observation",
        "session_date_et": str(session),
    }
    if finished > (as_of or datetime.now(UTC)):
        return {**report, "status": "pending"}
    if (
        manifest["provider"] != stream.URL
        or manifest["feed"] != stream.FEED
        or manifest["requested_trades"] != list(stream.SYMBOLS)
        or parse_utc(manifest["event_start_utc"]) != start
        or parse_utc(manifest["event_end_utc"]) != end
        or not manifest["websockets_version"]
        or not start + stream.DELAY - LEAD <= started < start + stream.DELAY
        or finished < started
    ):
        raise ValueError("Unexpected delayed SIP revision archive provenance")
    frames = safe_read(checked_path(attempt / "frames.jsonl"))
    digest = sha256(frames).hexdigest()
    if digest != manifest["frames_sha256"] or (frames and not frames.endswith(b"\n")):
        raise ValueError("Delayed SIP revision frames disagreed with their manifest")
    subscription = manifest["subscription"]
    channels = stream.acknowledged_channels(subscription["raw"]) if subscription else None
    subscribed = parse_utc(subscription["received_at"]) if subscription else None
    if subscribed is not None and not started <= subscribed <= finished:
        raise ValueError("Delayed SIP subscription clock is outside the connection")
    counts, revisions = inspect_frames(frames, session, start, end, subscribed, finished, deadline)
    transport_verified = (
        subscribed is not None
        and subscribed < start + stream.DELAY
        and finished >= deadline
        and manifest["interruption"] is None
    )
    return {
        **report,
        "status": "verified_transport" if transport_verified else "incomplete_transport",
        "feed": stream.FEED,
        "capture_started_at_utc": started.isoformat(),
        "capture_finished_at_utc": finished.isoformat(),
        "delayed_window_start_utc": (start + stream.DELAY).isoformat(),
        "delayed_window_cutoff_utc": (end + stream.DELAY).isoformat(),
        "acknowledged_channels": channels,
        "interruption": manifest["interruption"],
        "counts_by_symbol": counts,
        "revision_receipts": revisions,
        "manifest_sha256": sha256(raw_manifest).hexdigest(),
        "frames_sha256": digest,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--verify", type=Path)
    mode.add_argument("--preflight", action="store_true")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        if args.preflight:
            receipt = asyncio.run(stream.preflight(Credentials.from_environment()))
            target = checked_path(root / ARCHIVE / "preflight" / f"{uuid4().hex}.json")
            report = {
                "feed": stream.FEED,
                "subscription_receipt": receipt,
                "acknowledged_channels": stream.acknowledged_channels(receipt["raw"]),
            }
            publish(target, report)
            print(json.dumps({**report, "preflight_receipt_sha256": file_sha256(target)}))
            return 0
        if args.verify is not None:
            attempt = _check(args.verify, collection=True)
        else:
            attempt = checked_path(root / ARCHIVE / str(args.session) / uuid4().hex)
            attempt.mkdir(mode=0o700, parents=True)
            asyncio.run(capture(attempt, args.session, Credentials.from_environment()))
        report = verify(attempt)
        if report["status"] != "pending":
            publish(checked_path(attempt / "verification.json"), report)
        print(json.dumps(report, sort_keys=True))
        return int(report["status"] != "verified_transport")
    except (OSError, KeyError, RuntimeError, TypeError, ValueError, MissingCredentials) as error:
        parser.error(str(error))
    except WebSocketException as error:
        parser.error(f"Delayed SIP transport failed: {type(error).__name__}")


if __name__ == "__main__":
    raise SystemExit(main())
