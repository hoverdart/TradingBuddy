"""Observe IEX quote and minute-bar receipts around prospective EIA clocks."""

import argparse
import asyncio
import json
from collections import Counter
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
from probe_alpaca_stream import MINUTE, URL, decode_message, opening_bar_events

from buddycore.bars import has_completed_bar_receipt
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.research.alpaca_bar_revisions import project_bar_revisions

ARCHIVE = Path("data/quarantine/eia-release-iex-observer-v1")
BEFORE = timedelta(minutes=1)
AFTER = timedelta(minutes=8)
SUPPLEMENTAL_AFTER = timedelta(minutes=14)
BAR_GRACE = timedelta(seconds=45)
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


def planned_capture_end(slot):
    return pd.Timestamp(slot["mark_utc"]) + SUPPLEMENTAL_AFTER


def market_from_frames(frames, session, start, end, *, include_bars, symbols=SYMBOLS):
    quotes = {symbol: [] for symbol in symbols}
    versions = {"b": [], "u": []} if include_bars else None
    for received, raw in frames:
        rows = decode_message(raw, parse_float=Decimal)
        for row in rows:
            if row["T"] != "q":
                if versions is None or row["T"] not in versions:
                    raise ValueError("Unexpected channel in the EIA IEX window")
                continue
            if row.get("S") not in quotes:
                raise ValueError("Unexpected quote symbol in the EIA IEX window")
            event = timestamp(row)
            if event > received:
                raise ValueError("EIA quote event is dated after its local receipt")
            if start <= event < end:
                usable = usable_quote(row)
                if usable and (row.get("bx"), row.get("ax")) != ("V", "V"):
                    raise ValueError("Two-sided quote has an unexpected IEX venue")
                key = tuple(row.get(field) for field in BOOK_FIELDS)
                quotes[row["S"]].append((event, received, key, usable))
        if versions is not None:
            bars = [row for row in rows if row["T"] != "q"]
            for channel, item in opening_bar_events(
                raw,
                bars,
                received,
                start,
                session,
                minutes=(end - start) // MINUTE,
                include_updates=True,
                symbols=symbols,
            ):
                versions[channel].append(item)
    return quotes, versions


def latest_quote(quotes, cutoff):
    current = None
    count = 0
    for event, received, key, usable in quotes:
        if cutoff - BEFORE <= event < cutoff and received <= cutoff:
            current = later_book(current, LatestBook(event.value, {key: (received, usable)}))
            count += 1
    return current, count


def checkpoint(records, cutoff):
    report = {}
    for symbol, quotes in records.items():
        current, count = latest_quote(quotes, cutoff)
        state = boundary_state(current, cutoff)
        if state["status"] == "two_sided_quote":
            ((_, bid, _, _, ask, _),) = current.books.keys()
            state["spread_bps"] = round(float(20_000 * (ask - bid) / (ask + bid)), 6)
        report[symbol] = {"receipt_visible_updates_in_preceding_minute": count, **state}
    return report


def bar_grid(versions, start, end, cutoff, *, symbols=SYMBOLS):
    """Describe only completed minutes and the bar version available at the cutoff."""
    initial, revisions, unresolved = project_bar_revisions(versions["b"], versions["u"], cutoff)
    visible = [item for item in versions["b"] if item.available_at <= cutoff]
    counts = Counter(
        (item.symbol, item.event_time) for item in visible if has_completed_bar_receipt(item)
    )
    early = {
        (item.symbol, item.event_time) for item in visible if not has_completed_bar_receipt(item)
    }
    completed = (min(cutoff, end) - start) // MINUTE
    result = {}
    for symbol in symbols:
        minutes = []
        for index in range(completed):
            opened = start + index * MINUTE
            key = (symbol, opened)
            row = {"minute_start_utc": opened.isoformat()}
            if counts[key] > 1:
                row["status"] = "duplicate_initial"
            elif key in unresolved:
                row["status"] = "unresolved_revision"
            elif key in initial:
                chosen = revisions.get(key, initial[key])
                row.update(
                    status="available",
                    version="revision" if key in revisions else "initial",
                    available_at_utc=chosen.available_at.isoformat(),
                    frame_sha256=chosen.vendor_response_hash,
                    bar=chosen.bar.model_dump(mode="json"),
                )
            else:
                row["status"] = "received_before_minute_end" if key in early else "missing_initial"
            minutes.append(row)
        result[symbol] = {
            "expected_minutes": completed,
            "available_minutes": sum(row["status"] == "available" for row in minutes),
            "minutes": minutes,
        }
    return result


def market_checkpoint(evidence, start, end, cutoff, *, symbols=SYMBOLS):
    quotes, versions = evidence
    result = {"cutoff_utc": cutoff.isoformat(), "quotes": checkpoint(quotes, cutoff)}
    if versions is not None:
        result["completed_bars"] = bar_grid(versions, start, end, cutoff, symbols=symbols)
    return result


def verify(
    attempt,
    slot,
    *,
    preflight=False,
    captured_by=None,
    symbols=SYMBOLS,
    quote_only=False,
    checkpoint_minutes=CHECKPOINT_MINUTES,
    allow_supplemental=True,
):
    report = {"feed": "iex", "clock": "observed_quote_receipt_reconstruction", **slot}
    manifest_path = checked(attempt / "manifest.json")
    if not manifest_path.exists():
        status = "capture_incomplete" if attempt.exists() else "unobserved"
        return {**report, "status": status}, None
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    started, finished = pd.Timestamp(manifest["started_at"]), pd.Timestamp(manifest["finished_at"])
    if captured_by is not None and finished > captured_by:
        return {**report, "status": "capture_pending"}, None
    frames_bytes = checked(attempt / "frames.jsonl").read_bytes()
    frame_digest = sha256(frames_bytes).hexdigest()
    start, end = pd.Timestamp(slot["start_utc"]), pd.Timestamp(slot["end_utc"])
    capture_end = pd.Timestamp(manifest["window_end_at"])
    include_bars = "requested_bars" in manifest or "requested_updated_bars" in manifest
    if quote_only and include_bars:
        raise ValueError("Expected a quote-only IEX archive")
    deadline = capture_end + (BAR_GRACE if include_bars else stream.GRACE)
    allowed_ends = (
        (end, planned_capture_end(slot)) if include_bars and allow_supplemental else (end,)
    )
    if include_bars and (
        manifest.get("requested_bars") != list(symbols)
        or manifest.get("requested_updated_bars") != list(symbols)
        or pd.Timestamp(manifest.get("capture_deadline_at")) != deadline
    ):
        raise ValueError("EIA IEX bar subscription or capture deadline disagrees")
    if (
        manifest["endpoint"] != URL
        or manifest["feed"] != "iex"
        or manifest["requested_quotes"] != list(symbols)
        or manifest.get("requested_statuses")
        or manifest["session_date_et"] != slot["session_date_et"]
        or manifest["mode"] != ("preflight" if preflight else "capture")
        or manifest["frames_sha256"] != frame_digest
        or not manifest["websockets_version"]
        or (frames_bytes and not frames_bytes.endswith(b"\n"))
        or pd.Timestamp(manifest["window_start_at"]) != start
        or capture_end not in allowed_ends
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
    if include_bars:
        report["capture_channels"] = ["quotes", "bars", "updatedBars"]
    if manifest["interruption"] is not None:
        return {**report, "status": "interrupted"}, None
    if len(frames) < 3:
        raise ValueError("Incomplete IEX handshake without a recorded interruption")
    subscribed, _ = stream.replay_subscription(frames, symbols=symbols, include_bars=include_bars)
    report["subscribed_at_utc"] = subscribed.isoformat()
    if preflight:
        return {**report, "status": "subscription_acknowledged"}, None
    if subscribed > start or finished < deadline:
        return {**report, "status": "window_not_covered"}, None
    session = date.fromisoformat(slot["session_date_et"])
    evidence = market_from_frames(
        frames[3:], session, start, capture_end, include_bars=include_bars, symbols=symbols
    )
    quotes, versions = evidence
    mark = pd.Timestamp(slot["mark_utc"])
    checkpoints = {}
    for minutes in checkpoint_minutes:
        cutoff = mark + timedelta(minutes=minutes)
        checkpoints[str(minutes)] = market_checkpoint(evidence, start, end, cutoff, symbols=symbols)
    report.update(
        status="observed",
        quote_updates={
            symbol: sum(row[0] < end for row in rows) for symbol, rows in quotes.items()
        },
        checkpoints=checkpoints,
    )
    if versions is not None:
        report["completed_bars_after_capture"] = bar_grid(
            versions, start, end, finished, symbols=symbols
        )
        if capture_end > end:
            report["supplemental_observation_end_utc"] = capture_end.isoformat()
            report["supplemental_completed_bars_after_capture"] = bar_grid(
                versions, end, capture_end, finished, symbols=symbols
            )
    return report, evidence


def verified_report(root, attempt, slot, *, preflight=False):
    report, evidence = verify(attempt, slot, preflight=preflight)
    if evidence is not None and slot["role"] == "release":
        day = date.fromisoformat(slot["session_date_et"])
        start, end = pd.Timestamp(slot["start_utc"]), pd.Timestamp(slot["end_utc"])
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
                    **market_checkpoint(evidence, start, end, available),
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
            print(
                json.dumps(
                    [
                        {**slot, "planned_capture_end_utc": planned_capture_end(slot).isoformat()}
                        for slot in slots.values()
                    ],
                    indent=2,
                )
            )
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
            start = eia.stamp(slot["start_utc"])
            end = planned_capture_end(slot)
            asyncio.run(
                stream.capture_quote_window(
                    attempt,
                    Credentials.from_environment(),
                    day,
                    start,
                    end,
                    preflight=preflight,
                    symbols=SYMBOLS,
                    include_bars=True,
                    grace=BAR_GRACE,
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
