"""Independently verify a captured opening session and replay its availability times."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from probe_alpaca_stream import (
    FEED,
    MINUTE,
    MODEL_MINUTES,
    PROBE_MINUTES,
    SYMBOLS,
    URL,
    arrival_record,
    check_subscription,
    decode_message,
    opening_archive,
    opening_bar_events,
    opening_bounds,
    requested_channels,
)

from buddycore.clock import ReplayClock
from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish


def safe_read(path: Path) -> bytes:
    if _check(path, collection=True) != path:
        raise ValueError("Stream evidence path contains a symlink")
    return path.read_bytes()


def parse_utc(value):
    return utc(datetime.fromisoformat(value))


def revision_projection(observations, revisions, cutoff):
    originals = {
        (item.symbol, item.event_time): item for item in observations if item.available_at <= cutoff
    }
    latest, unresolved = {}, set()
    for item in revisions:
        if item.available_at > cutoff:
            continue
        key = (item.symbol, item.event_time)
        prior = latest.get(key, originals.get(key))
        if (
            prior is None
            or item.received_time < item.bar.end
            or item.available_at <= prior.available_at
        ):
            unresolved.add(key)
        else:
            latest[key] = item
    return {
        "cutoff_at_utc": cutoff.isoformat(),
        "initial_bars_visible": len(originals),
        "applied_revisions": [
            {
                **arrival_record(item),
                "initial_frame_sha256": originals[key].vendor_response_hash,
                "revision_frame_sha256": item.vendor_response_hash,
                "changed_ohlcv_fields": [
                    field
                    for field in ("open", "high", "low", "close", "volume")
                    if getattr(originals[key].bar, field) != getattr(item.bar, field)
                ],
            }
            for key, item in sorted(latest.items())
            if key not in unresolved
        ],
        "unresolved_minutes": [[symbol, stamp.isoformat()] for symbol, stamp in sorted(unresolved)],
    }


def read_attempt(archive, session, opening, deadline, *, minutes=PROBE_MINUTES):
    manifest_bytes = safe_read(archive / "manifest.json")
    manifest = json.loads(manifest_bytes)
    include_updates = "updatedBars" in manifest["subscription"]
    expected_metadata = {
        "provider": URL,
        "feed": FEED,
        "adjustment": "raw_stream",
        "session_date_et": session.isoformat(),
        "subscription": requested_channels(include_updates),
        "first_minute_utc": opening.isoformat(),
        "last_minute_utc": (opening + (minutes - 1) * MINUTE).isoformat(),
        "deadline_utc": deadline.isoformat(),
    }
    if any(manifest.get(key) != value for key, value in expected_metadata.items()):
        raise ValueError("Unexpected feed, session, or opening window in receipt")
    started, finished = (parse_utc(manifest[key]) for key in ("started_at", "finished_at"))
    if not opening - 2 * MINUTE <= started < deadline or finished < started:
        raise ValueError("Capture timestamps are outside the opening probe window")

    frames = safe_read(archive / "frames.jsonl")
    frames_digest = sha256(frames).hexdigest()
    if frames_digest != manifest["frames_sha256"]:
        raise ValueError("Raw frame checksum mismatch")
    subscriptions = [parse_utc(stamp) for stamp in manifest["subscriptions_at"]]
    if subscriptions != sorted(subscriptions) or not all(
        started <= stamp <= finished for stamp in subscriptions
    ):
        raise ValueError("Invalid subscription timestamps")
    if include_updates:
        confirmations = manifest["subscription_frames"]
        if [parse_utc(frame["received_at"]) for frame in confirmations] != subscriptions:
            raise ValueError("Subscription confirmation frame times disagree")
        for frame in confirmations:
            check_subscription(decode_message(frame["raw"]), include_updates)
    observations, revisions = [], []
    last_received = started
    for line in frames.splitlines():
        envelope = json.loads(line)
        received = parse_utc(envelope["received_at"])
        if not last_received <= received <= min(deadline, finished):
            raise ValueError("Raw frame receipt is out of order or past the capture deadline")
        if not subscriptions or received < subscriptions[0]:
            raise ValueError("A frame was recorded before subscription")
        last_received = received
        raw = envelope["raw"]
        items = opening_bar_events(
            raw,
            decode_message(raw),
            received,
            opening,
            session,
            minutes=minutes,
            include_updates=include_updates,
        )
        if not items:
            raise ValueError("Archived frame contains no scoped opening observation")
        for channel, item in items:
            (observations if channel == "b" else revisions).append(item)

    arrivals = [arrival_record(item) for item in observations]
    expected = [
        [symbol, (opening + minute * MINUTE).isoformat()]
        for symbol in SYMBOLS
        for minute in range(minutes)
    ]
    counts = Counter((item["symbol"], item["event_time"]) for item in arrivals)
    missing = [item for item in expected if not counts[tuple(item)]]
    duplicates = [item for item in expected if counts[tuple(item)] > 1]
    early = any(row["receive_delay_ms"] < 0 for row in arrivals)
    derived = {
        "arrivals": arrivals,
        "record_count": len(arrivals),
        "missing": missing,
        "duplicates": duplicates,
        "bar_before_end": early,
    }
    if include_updates:
        derived["revision_arrivals"] = [arrival_record(item) for item in revisions]
    if any(manifest.get(key) != value for key, value in derived.items()):
        raise ValueError("Raw frame evidence disagrees with the receipt")
    blockers = []
    if missing or duplicates or early:
        blockers.append("missing_duplicate_or_early_bar")
    if len(subscriptions) != 1 or subscriptions[0] >= opening + MINUTE:
        blockers.append("subscription_did_not_cover_first_bar")
    if finished < deadline:
        blockers.append("capture_ended_before_deadline")
    if manifest["status"] != "complete" or manifest["interruptions"]:
        blockers.append("capture_incomplete_or_interrupted")

    visibility_checks = 0
    if not blockers:
        clock = ReplayClock(observations)
        for item in observations:
            before = item.available_at - timedelta(microseconds=1)
            if item in clock.visible_bars(before) or item not in clock.visible_bars(
                item.available_at
            ):
                raise ValueError("Replay visibility disagrees with recorded availability")
            visibility_checks += 2
    result = {
        "session_date_et": session.isoformat(),
        "feed": FEED,
        "status": "verified" if not blockers else "incomplete",
        "blockers": blockers,
        "record_count": len(arrivals),
        "manifest_sha256": sha256(manifest_bytes).hexdigest(),
        "frames_sha256": frames_digest,
        "replay_visibility_checks": visibility_checks,
        "maximum_local_receipt_delay_ms": max(
            (row["receive_delay_ms"] for row in arrivals), default=None
        ),
    }
    if minutes == MODEL_MINUTES:
        cutoff = opening + minutes * MINUTE
        visible = ReplayClock(observations).visible_bars(cutoff)
        available = {(bar.symbol, bar.event_time.isoformat()) for bar in visible}
        at_cutoff = [item for item in expected if tuple(item) not in available]
        result["model_input_cutoff"] = {
            "cutoff_at_utc": cutoff.isoformat(),
            "expected_bars_per_symbol": minutes,
            "recorded_bars_by_symbol": {
                symbol: sum(row[0] == symbol for row in available) for symbol in SYMBOLS
            },
            "missing_at_cutoff": at_cutoff,
            "complete_minute_grid_at_cutoff": not (blockers or at_cutoff),
        }
    if include_updates:
        result["bar_revisions"] = {
            "received_count": len(revisions),
            "confirmed_channels": requested_channels(include_updates) if confirmations else {},
            "receipt_status": "unverified" if blockers else "verified",
            "cutoffs": (
                [
                    revision_projection(observations, revisions, cutoff)
                    for cutoff in (opening + minutes * MINUTE, deadline)
                ]
                if not blockers
                else []
            ),
        }
    return result, observations


def verify_attempt(archive, session, opening, deadline, *, minutes=PROBE_MINUTES):
    result, _ = read_attempt(archive, session, opening, deadline, minutes=minutes)
    return result


def cutoff_readiness(result, verification_sha256):
    cutoff = result["model_input_cutoff"]
    if result["status"] != "verified":
        reason, code = "capture_incomplete", 1
    elif not cutoff["complete_minute_grid_at_cutoff"]:
        reason, code = "opening_bars_unavailable_at_cutoff", 3
    else:
        reason, code = "opening_minute_grid_available", 0
    receipt = {
        "scope": "opening_minute_grid",
        "session_date_et": result["session_date_et"],
        "feed": FEED,
        "status": "ready" if code == 0 else "blocked",
        "reason": reason,
        "verification_sha256": verification_sha256,
        "model_input_cutoff": cutoff,
    }
    return receipt, code


def record_cutoff_readiness(verification, result):
    receipt, code = cutoff_readiness(result, sha256(safe_read(verification)).hexdigest())
    destination = verification.with_name("cutoff-readiness.json")
    if _check(destination, collection=True) != destination:
        raise ValueError("The cutoff readiness path contains a symlink")
    publish(destination, receipt)
    return receipt, code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--minutes", type=int, choices=(PROBE_MINUTES, MODEL_MINUTES), default=PROBE_MINUTES
    )
    parser.add_argument(
        "--require-cutoff",
        action="store_true",
        help="For the 30-minute window, publish cutoff readiness and exit 3 on late inputs",
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if args.require_cutoff and args.minutes != MODEL_MINUTES:
        parser.error("--require-cutoff requires --minutes 30")
    try:
        opening, deadline = opening_bounds(args.session, minutes=args.minutes)
        if datetime.now(UTC) < deadline:
            raise ValueError("The opening capture window is still pending")
        root = _check(args.root, collection=True)
        parent = opening_archive(root, args.session, args.minutes)
        if _check(parent, collection=True) != parent:
            raise ValueError("The stream archive path contains a symlink")
        attempts = sorted(parent.glob(f"{FEED}-*"))
        if len(attempts) != 1:
            raise ValueError(f"Expected one opening capture, found {len(attempts)}")
        (archive,) = attempts
        result = verify_attempt(archive, args.session, opening, deadline, minutes=args.minutes)
        destination = archive / "verification.json"
        if _check(destination, collection=True) != destination:
            raise ValueError("The stream verification path contains a symlink")
        publish(destination, result)
        if args.require_cutoff:
            result, code = record_cutoff_readiness(destination, result)
        else:
            code = int(result["status"] != "verified")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
