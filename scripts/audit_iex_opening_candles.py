"""Audit five-minute candle availability from original IEX opening receipts."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from probe_alpaca_stream import FEED, MODEL_MINUTES, RESEARCH_MINUTES, SYMBOLS, opening_bounds
from public_http_receipt import stamp
from verify_alpaca_stream import opening_capture, read_opening_versions

from tradingbuddy.data.access import _check
from tradingbuddy.features import FIVE_MINUTES
from tradingbuddy.research.alpaca_bar_revisions import project_bar_revisions
from tradingbuddy.research.candle_receipts import assemble_five_minute_receipt
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-opening-five-minute-receipts-v1")
FIELDS = ("open", "high", "low", "close", "volume")


def receipt_summary(receipt, end):
    item = receipt.observation
    if item is None:
        return {
            "status": "unavailable",
            "missing_minute_starts_utc": [
                stamp.isoformat() for stamp in receipt.missing_minute_starts
            ],
            "duplicate_minute_starts_utc": [
                stamp.isoformat() for stamp in receipt.duplicate_minute_starts
            ],
        }
    return {
        "status": "ready",
        "available_at_utc": item.available_at.isoformat(),
        "delay_from_close_ms": (item.available_at - end) / timedelta(milliseconds=1),
        "component_sha256": item.vendor_response_hash,
    }


def candle_at(initial, revised, opening, start, cutoff):
    end = start + FIVE_MINUTES
    original = assemble_five_minute_receipt(
        initial, session_open=opening, start=start, as_of=cutoff
    )
    report = {"as_of_utc": cutoff.isoformat(), "initial": receipt_summary(original, end)}
    if revised is None:
        return {**report, "with_updates": {"status": "channel_unobserved"}}

    originals, latest, unresolved = project_bar_revisions(initial, revised, cutoff)
    unresolved = sorted(event for _, event in unresolved if start <= event < end)
    if unresolved:
        return {
            **report,
            "with_updates": {
                "status": "unresolved_minute_updates",
                "minute_starts_utc": [stamp.isoformat() for stamp in unresolved],
            },
        }
    updated = assemble_five_minute_receipt(
        (originals | latest).values(), session_open=opening, start=start, as_of=cutoff
    )
    result = receipt_summary(updated, end)
    if original.observation is not None and updated.observation is not None:
        before, after = original.observation.bar, updated.observation.bar
        result["changed_fields"] = [
            name for name in FIELDS if getattr(before, name) != getattr(after, name)
        ]
    return {**report, "with_updates": result}


def candle_windows(opening, deadline, initial, updates, minutes):
    grouped = {
        symbol: (
            [item for item in initial if item.symbol == symbol],
            [item for item in updates if item.symbol == symbol] if updates is not None else None,
        )
        for symbol in SYMBOLS
    }
    windows = []
    for index in range(minutes // 5):
        start = opening + index * FIVE_MINUTES
        end = start + FIVE_MINUTES
        symbols = {}
        for symbol, (bars, revisions) in grouped.items():
            at_deadline = candle_at(bars, revisions, opening, start, deadline)
            completed = at_deadline["initial"].get("available_at_utc")
            symbols[symbol] = {
                "at_scheduled_close": candle_at(bars, revisions, opening, start, end),
                "at_first_complete_receipt": candle_at(
                    bars, revisions, opening, start, stamp(completed)
                )
                if completed is not None
                else None,
                "at_capture_deadline": at_deadline,
            }
        windows.append(
            {"start_utc": start.isoformat(), "close_utc": end.isoformat(), "symbols": symbols}
        )
    return windows


def committed_observations(initial, updates, entries):
    recorded = {
        (entry["frame_sha256"], stamp(entry["received_at_utc"])): stamp(entry["committed_at_utc"])
        for entry in entries
    }
    if len(recorded) != len(entries):
        raise ValueError("Multiple frame commits share the same frame hash and receipt clock")

    def project(items):
        return [
            item.model_copy(
                update={
                    "available_at": max(
                        item.available_at,
                        recorded[item.vendor_response_hash, item.received_time],
                    )
                }
            )
            for item in items
        ]

    return project(initial), project(updates) if updates is not None else None


def audit(root, session, at, *, minutes=MODEL_MINUTES):
    opening, deadline = opening_bounds(session, minutes=minutes)
    timing = {
        "scope": "iex_opening_five_minute_receipt_availability",
        "session_date_et": session.isoformat(),
        "feed": FEED,
        "capture_deadline_utc": deadline.isoformat(),
        "audit_as_of_utc": at.isoformat(),
    }
    if at < deadline:
        return {**timing, "status": "pending"}
    attempt, manifest, blocker = opening_capture(root, session, at, minutes)
    if blocker:
        return {**timing, "status": "unfinished" if attempt else "not_observed", "reason": blocker}
    checked, observations, revisions = read_opening_versions(
        attempt, session, opening, deadline, minutes=minutes, include_commit_receipts=True
    )
    if checked["manifest_sha256"] != sha256(manifest).hexdigest():
        raise ValueError("Opening manifest changed during the candle archive audit")
    evidence = {
        **timing,
        "manifest_sha256": checked["manifest_sha256"],
        "frames_sha256": checked["frames_sha256"],
    }
    if checked["status"] != "verified":
        return {**evidence, "status": "unverified", "blockers": checked["blockers"]}
    if "bar_revisions" not in checked:
        revisions = None
    report = {
        **evidence,
        "status": "verified",
        "windows": candle_windows(opening, deadline, observations, revisions, minutes),
    }
    if "frame_commit_receipts" in checked:
        entries = checked["frame_commit_receipts"]
        committed, committed_updates = committed_observations(observations, revisions, entries)
        report["committed_frames"] = {
            "verified_frame_commits": len(entries),
            "windows": candle_windows(opening, deadline, committed, committed_updates, minutes),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument(
        "--minutes", type=int, choices=(MODEL_MINUTES, RESEARCH_MINUTES), default=MODEL_MINUTES
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        now = datetime.now(UTC)
        if args.as_of is not None and args.as_of > now:
            raise ValueError("The receipt cutoff cannot be in the future")
        at = args.as_of or now
        report = audit(root, args.session, at, minutes=args.minutes)
        if args.retain:
            name = f"{args.minutes}m-{at:%Y%m%dT%H%M%S%fZ}.json"
            path = root / ARCHIVE / args.session.isoformat() / name
            if _check(path, collection=True) != path:
                raise ValueError("The candle audit path contains a symlink")
            publish(path, report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] in {"pending", "verified"} else 3


if __name__ == "__main__":
    raise SystemExit(main())
