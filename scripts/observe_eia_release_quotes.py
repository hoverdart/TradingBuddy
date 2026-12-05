"""Observe IEX quote receipts around prospective EIA and comparison clocks."""

import argparse
import asyncio
import json
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import observe_eia_crude_inventory as eia
import observe_employment_iex_quotes as stream
import pandas as pd
from audit_eia_release_quotes import SYMBOLS, match_release_marks
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp, usable_quote
from opening_quote_clock import BOOK_FIELDS, LatestBook, boundary_state, later_book
from opening_receipt_publication import checked, now_utc
from probe_alpaca_stream import URL, decode_message

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials

ARCHIVE = Path("data/quarantine/eia-release-iex-observer-v1")
BEFORE = timedelta(minutes=1)
AFTER = timedelta(minutes=8)
CHECKPOINT_MINUTES = (0, 1, 6, 8)


def plan():
    releases = {day: pd.Timestamp(eia.scheduled_at(day)) for day in eia.pilot_releases()}
    result = {}
    for pair in match_release_marks(releases):
        release = pair["release"][0]
        for role, (day, mark) in pair.items():
            if day in result:
                raise ValueError(f"Multiple quote capture roles on {day}")
            start, end = mark - BEFORE, mark + AFTER
            result[day] = {
                "session_date_et": str(day),
                "reference_release_date_et": str(release),
                "role": role,
                "mark_utc": mark.isoformat(),
                "launch_utc": (start - timedelta(minutes=1)).isoformat(),
                "start_utc": start.isoformat(),
                "end_utc": end.isoformat(),
            }
    return result


def quotes_from_frames(frames, start, end):
    records = {symbol: [] for symbol in SYMBOLS}
    for received, raw in frames:
        for row in decode_message(raw, parse_float=Decimal):
            if row["T"] != "q" or row.get("S") not in records:
                raise ValueError("Unexpected message in the EIA IEX quote window")
            event = timestamp(row)
            if event > received:
                raise ValueError("EIA quote event is dated after its local receipt")
            if start <= event < end:
                usable = usable_quote(row)
                if usable and (row.get("bx"), row.get("ax")) != ("V", "V"):
                    raise ValueError("Two-sided quote has an unexpected IEX venue")
                key = tuple(row.get(field) for field in BOOK_FIELDS)
                records[row["S"]].append((event, received, key, usable))
    return records


def checkpoint(records, cutoff):
    report = {}
    for symbol, quotes in records.items():
        current = None
        count = 0
        for event, received, key, usable in quotes:
            if cutoff - BEFORE <= event < cutoff and received <= cutoff:
                current = later_book(current, LatestBook(event.value, {key: (received, usable)}))
                count += 1
        state = boundary_state(current, cutoff)
        if state["status"] == "two_sided_quote":
            ((_, bid, _, _, ask, _),) = current.books.keys()
            state["spread_bps"] = round(float(20_000 * (ask - bid) / (ask + bid)), 6)
        report[symbol] = {"receipt_visible_updates_in_preceding_minute": count, **state}
    return report


def verify(attempt, slot, *, preflight=False):
    report = {"feed": "iex", "clock": "observed_quote_receipt_reconstruction", **slot}
    manifest_path = checked(attempt / "manifest.json")
    if not manifest_path.exists():
        status = "capture_incomplete" if attempt.exists() else "unobserved"
        return {**report, "status": status}, None
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    frames_bytes = checked(attempt / "frames.jsonl").read_bytes()
    frame_digest = sha256(frames_bytes).hexdigest()
    start, end = pd.Timestamp(slot["start_utc"]), pd.Timestamp(slot["end_utc"])
    started, finished = pd.Timestamp(manifest["started_at"]), pd.Timestamp(manifest["finished_at"])
    if (
        manifest["endpoint"] != URL
        or manifest["feed"] != "iex"
        or manifest["requested_quotes"] != list(SYMBOLS)
        or manifest.get("requested_statuses")
        or manifest["session_date_et"] != slot["session_date_et"]
        or manifest["mode"] != ("preflight" if preflight else "capture")
        or manifest["frames_sha256"] != frame_digest
        or not manifest["websockets_version"]
        or (frames_bytes and not frames_bytes.endswith(b"\n"))
        or pd.Timestamp(manifest["window_start_at"]) != start
        or pd.Timestamp(manifest["window_end_at"]) != end
        or finished < started
        or (not preflight and not start - stream.START_LEAD <= started < start)
    ):
        raise ValueError("EIA IEX archive provenance disagrees")
    frames = list(stream.parse_inbound(frames_bytes, started, finished))
    if len(frames) != manifest["frame_count"]:
        raise ValueError("EIA IEX frame count disagrees")
    report.update(
        raw_frames_sha256=frame_digest,
        manifest_sha256=sha256(manifest_bytes).hexdigest(),
        frame_count=len(frames),
        interruption=manifest["interruption"],
    )
    if manifest["interruption"] is not None:
        return {**report, "status": "interrupted"}, None
    if len(frames) < 3:
        raise ValueError("Incomplete IEX handshake without a recorded interruption")
    subscribed, _ = stream.replay_subscription(frames, symbols=SYMBOLS)
    report["subscribed_at_utc"] = subscribed.isoformat()
    if preflight:
        return {**report, "status": "subscription_acknowledged"}, None
    if subscribed > start or finished < end + stream.GRACE:
        return {**report, "status": "window_not_covered"}, None
    records = quotes_from_frames(frames[3:], start, end)
    mark = pd.Timestamp(slot["mark_utc"])
    checkpoints = {}
    for minutes in CHECKPOINT_MINUTES:
        cutoff = mark + timedelta(minutes=minutes)
        checkpoints[str(minutes)] = {
            "cutoff_utc": cutoff.isoformat(),
            "quotes": checkpoint(records, cutoff),
        }
    report.update(
        status="observed",
        quote_updates={symbol: len(rows) for symbol, rows in records.items()},
        checkpoints=checkpoints,
    )
    return report, records


def verified_report(root, attempt, slot, *, preflight=False):
    report, records = verify(attempt, slot, preflight=preflight)
    if records is not None and slot["role"] == "release":
        day = date.fromisoformat(slot["session_date_et"])
        end = pd.Timestamp(slot["end_utc"])
        publisher = checked(root / eia.ARCHIVE / "scheduled" / str(day))
        result = eia.replay(publisher, day, end)
        first = result["first_verified"]
        alignment = {"status": "publisher_unobserved_in_window", "window_end_utc": end.isoformat()}
        if first is not None:
            available = pd.Timestamp(first["available_at_utc"])
            if pd.Timestamp(slot["mark_utc"]) <= available <= end:
                alignment = {
                    "status": "publisher_observed_in_window",
                    "publisher_archive_sha256": first["archive_sha256"],
                    "cutoff_utc": available.isoformat(),
                    "quotes": checkpoint(records, available),
                }
        report["eia_alignment"] = alignment
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "run-due", "preflight", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat)
    args = parser.parse_args()
    if (args.session is not None) != (args.mode == "verify"):
        parser.error("--session is required for verify only")
    try:
        slots = plan()
        if args.mode == "plan":
            print(json.dumps(list(slots.values()), indent=2))
            return 0
        clock = now_utc()
        preflight = args.mode == "preflight"
        day = args.session or clock.astimezone(eia.EASTERN).date()
        if preflight:
            slot = next(iter(slots.values()))
            day = date.fromisoformat(slot["session_date_et"])
        else:
            slot = slots.get(day)
        if args.mode == "run-due" and (
            slot is None
            or not pd.Timestamp(slot["start_utc"]) - stream.START_LEAD
            <= clock
            < pd.Timestamp(slot["start_utc"])
        ):
            print(json.dumps({"status": "outside_capture_window"}))
            return 0
        if slot is None:
            raise ValueError("Session is outside the EIA IEX capture pilot")
        root = _check(args.root, collection=True)
        directory = root / ARCHIVE
        attempt = checked(
            directory / "preflight" / f"{clock:%Y%m%dT%H%M%S%fZ}"
            if preflight
            else directory / str(day)
        )
        if args.mode in ("run-due", "preflight") and not attempt.exists():
            start, end = (eia.stamp(slot[field]) for field in ("start_utc", "end_utc"))
            asyncio.run(
                stream.capture_quote_window(
                    attempt,
                    Credentials.from_environment(),
                    day,
                    start,
                    end,
                    preflight=preflight,
                    symbols=SYMBOLS,
                )
            )
        report = verified_report(root, attempt, slot, preflight=preflight)
        print(json.dumps(report, indent=2, allow_nan=False))
        return (
            0 if report["status"] in ("observed", "subscription_acknowledged", "unobserved") else 3
        )
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
