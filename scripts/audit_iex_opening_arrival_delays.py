"""Measure when the two initial IEX bars for each opening minute were locally available."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from statistics import median

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report
from probe_alpaca_stream import FEED, MINUTE, MODEL_MINUTES, SYMBOLS, opening_bounds
from public_http_receipt import stamp
from verify_alpaca_stream import committed_observations, opening_capture, read_opening_versions

from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/iex-opening-arrival-delays-v1")
MICROSECOND = timedelta(microseconds=1)


def availability(opening, observations):
    available = {(item.symbol, item.event_time): item.available_at for item in observations}
    rows = []
    for index in range(MODEL_MINUTES):
        start = opening + index * MINUTE
        end = start + MINUTE
        clocks = {symbol: available[symbol, start] for symbol in SYMBOLS}
        pair = max(clocks.values())
        rows.append(
            {
                "closed_at_utc": end.isoformat(),
                "available_at_utc_by_symbol": {
                    symbol: clock.isoformat() for symbol, clock in clocks.items()
                },
                "pair_available_at_utc": pair.isoformat(),
                "pair_delay_from_close_us": (pair - end) // MICROSECOND,
            }
        )
    delays = [row["pair_delay_from_close_us"] for row in rows]
    return {
        "pairs_available_by_minute_end": sum(delay <= 0 for delay in delays),
        "minimum_pair_delay_us": min(delays),
        "median_pair_delay_us": median(delays),
        "maximum_pair_delay_us": max(delays),
        "final_pair_delay_us": delays[-1],
        "first_complete_grid_utc": max(available.values()).isoformat(),
        "minutes": rows,
    }


def audit_session(root, session, at):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    timing = {
        "model_cutoff_utc": (opening + MODEL_MINUTES * MINUTE).isoformat(),
        "capture_deadline_utc": deadline.isoformat(),
    }
    if at < deadline:
        return {**timing, "status": "pending"}
    archive, manifest, blocker = opening_capture(root, session, at)
    if blocker:
        return {**timing, "status": blocker}
    verified, initial, revisions = read_opening_versions(
        archive, session, opening, deadline, minutes=MODEL_MINUTES, include_commit_receipts=True
    )
    if verified["manifest_sha256"] != sha256(manifest).hexdigest():
        raise ValueError("Opening manifest changed during the arrival audit")
    evidence = {
        **timing,
        "manifest_sha256": verified["manifest_sha256"],
        "frames_sha256": verified["frames_sha256"],
    }
    if verified["status"] != "verified":
        return {**evidence, "status": "unverified", "blockers": verified["blockers"]}

    live_prefix = verified.get("live_cutoff_observation")
    report = {
        **evidence,
        "status": "verified"
        if live_prefix is None or live_prefix["status"] == "verified"
        else "unverified",
        "local_frame_receipt": availability(opening, initial),
        "receipt_clock_cutoff": verified["model_input_cutoff"],
        "live_commit_prefix": live_prefix
        if live_prefix is not None
        else {"status": "not_recorded"},
        "local_frame_commit": {"status": "not_recorded"},
    }
    if entries := verified.get("frame_commit_receipts"):
        committed, _ = committed_observations(initial, revisions, entries)
        report["local_frame_commit"] = {
            "status": "verified",
            "verified_frame_commits": len(entries),
            **availability(opening, committed),
        }
    return report


def audit(root, start, end, at):
    calendar = schedule(start.isoformat(), end.isoformat())
    if calendar.empty:
        raise ValueError("No exchange sessions in the requested date range")
    sessions = {}
    for day in calendar.index:
        session = day.date()
        try:
            row = audit_session(root, session, at)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            row = {"status": "unverified", "reason": str(error)}
        sessions[session.isoformat()] = row
    return {
        "scope": "iex_opening_initial_bar_arrival_delays_v1",
        "feed": FEED,
        "as_of_utc": at.isoformat(),
        "expected_minutes": MODEL_MINUTES,
        "counts": dict(Counter(row["status"] for row in sessions.values())),
        "sessions": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = checked(args.root)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        now = datetime.now(UTC)
        at = args.as_of or now
        if at > now:
            raise ValueError("The audit cutoff cannot be in the future")
        report = audit(root, args.start, args.end, at)
        if args.retain:
            name = f"{args.start}--{args.end}-{at:%Y%m%dT%H%M%S%fZ}.json"
            publish_timed_report(checked(root / ARCHIVE / name), report)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return 3 if report["counts"].keys() - {"pending", "verified"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
