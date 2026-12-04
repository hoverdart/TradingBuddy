"""Observe IEX quote receipts around one archived Fed calendar slot."""

import argparse
import asyncio
import json
from datetime import date
from pathlib import Path

import audit_fomc_quote_calendar as fed
import observe_employment_iex_quotes as stream
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, stamp
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/fomc-quote-windows-v1")
SLOTS = {"statement": "meeting_slot", "press_conference": "press_conference_slot"}


def checked_path(path):
    if _check(path, collection=True) != path:
        raise ValueError("FOMC archive path contains a symlink")
    return path


def latest_verified(folder, session, as_of):
    for path in sorted(folder.glob("*.json"), reverse=True):
        report = fed.replay(safe_read(path), session, as_of)
        if report["status"] == "calendar_verified":
            return path, report
    raise ValueError("No verified Fed calendar receipts are available for this session")


def slot_time(report, checkpoint):
    return stamp(report["sources"]["monthly"][SLOTS[checkpoint]])


def read_bound_calendar(folder, name, session, as_of):
    if Path(name).name != name or not name.endswith(".json"):
        raise ValueError("Expected an archived Fed calendar receipt name")
    return fed.replay(safe_read(checked_path(folder / name)), session, as_of)


def plan(root, session, checkpoint, as_of):
    folder = checked_path(root / fed.ARCHIVE / session.isoformat())
    _, report = latest_verified(folder, session, as_of)
    mark = slot_time(report, checkpoint)
    return {
        "session_date_et": session.isoformat(),
        "checkpoint": checkpoint,
        "planned_launch_utc": (mark - 2 * stream.WINDOW).isoformat(),
        "window_start_utc": (mark - stream.WINDOW).isoformat(),
        "scheduled_mark_utc": mark.isoformat(),
        "window_end_utc": (mark + stream.WINDOW).isoformat(),
    }


def capture(root, attempt, session, checkpoint, expected):
    start, end = expected - stream.WINDOW, expected + stream.WINDOW
    now = now_utc()
    if not start - stream.START_LEAD <= now < start:
        raise ValueError("Start the FOMC quote observer before the first observation minute")
    if attempt.exists():
        raise ValueError("An attempt already exists for this FOMC quote window")

    folder = checked_path(root / fed.ARCHIVE / session.isoformat())
    previous_path, previous = latest_verified(folder, session, now)
    refresh_path = fed.capture(folder, session)
    refreshed_at = now_utc()
    refresh = fed.replay(safe_read(refresh_path), session, refreshed_at)
    if (
        refresh["sources"]["monthly"]["status"] == "observed"
        and slot_time(refresh, checkpoint) != expected
    ):
        raise ValueError("The refreshed Fed calendar moved the scheduled slot")
    source, schedule = previous_path, previous
    if refresh["status"] == "calendar_verified":
        source, schedule = refresh_path, refresh
    if slot_time(schedule, checkpoint) != expected:
        raise ValueError("The Fed calendar slot disagrees with the scheduled quote observer")
    if refreshed_at >= start:
        raise ValueError("Fed calendar refresh finished after the quote window started")
    credentials = Credentials.from_environment()
    attempt.mkdir(mode=0o700, parents=True)
    publish(
        attempt / "calendar-binding.json",
        {
            "session_date_et": session.isoformat(),
            "checkpoint": checkpoint,
            "calendar_receipt_file": source.name,
            "calendar_receipt_sha256": schedule["source_receipt_sha256"],
            "refresh_receipt_file": refresh_path.name,
            "refresh_receipt_sha256": refresh["source_receipt_sha256"],
            "refresh_status": refresh["status"],
            "bound_at_utc": refreshed_at.isoformat(),
            "scheduled_mark_utc": expected.isoformat(),
        },
    )
    asyncio.run(stream.capture_quote_window(attempt / "stream", credentials, session, start, end))


def verify(root, attempt, session, checkpoint):
    binding = json.loads(safe_read(attempt / "calendar-binding.json"))
    if binding["session_date_et"] != session.isoformat() or binding["checkpoint"] != checkpoint:
        raise ValueError("FOMC capture calendar binding disagrees with the requested slot")
    folder = checked_path(root / fed.ARCHIVE / session.isoformat())
    bound_at = stamp(binding["bound_at_utc"])
    calendar = read_bound_calendar(folder, binding["calendar_receipt_file"], session, bound_at)
    if (
        calendar["status"] != "calendar_verified"
        or calendar["source_receipt_sha256"] != binding["calendar_receipt_sha256"]
    ):
        raise ValueError("FOMC capture calendar receipt disagrees with the binding")
    mark = slot_time(calendar, checkpoint)
    if stamp(binding["scheduled_mark_utc"]) != mark or bound_at >= mark - stream.WINDOW:
        raise ValueError("FOMC capture used a mismatched or late calendar receipt")
    refresh = read_bound_calendar(folder, binding["refresh_receipt_file"], session, bound_at)
    if (
        refresh["source_receipt_sha256"] != binding["refresh_receipt_sha256"]
        or refresh["status"] != binding["refresh_status"]
        or (
            refresh["sources"]["monthly"]["status"] == "observed"
            and slot_time(refresh, checkpoint) != mark
        )
    ):
        raise ValueError("FOMC capture calendar refresh disagrees with the binding")
    report = stream.verify_quote_window(
        attempt / "stream",
        session,
        mark,
        include_receipt_cadence=True,
        include_quote_age=True,
        not_before=bound_at,
    )
    if report["mode"] != "capture":
        raise ValueError("Expected a market quote observation for the FOMC slot")
    report["scheduled_mark_utc"] = report.pop("scheduled_release_utc")
    return {
        **report,
        "scope": "fomc_scheduled_iex_quote_receipts",
        "checkpoint": checkpoint,
        "calendar_binding": binding,
        "actual_event_clock": "unmeasured",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "capture", "verify"))
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--checkpoint", required=True, choices=SLOTS)
    parser.add_argument("--expected-at", type=stamp, help="UTC calendar slot required for capture")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if (args.mode == "capture") != (args.expected_at is not None):
        parser.error("Capture requires --expected-at")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        day, slot = args.session, args.checkpoint
        if args.mode == "plan":
            result = plan(root, day, slot, now_utc())
        else:
            attempt = checked_path(root / ARCHIVE / day.isoformat() / slot)
            if args.mode == "capture":
                capture(root, attempt, day, slot, args.expected_at)
            result = verify(root, attempt, day, slot)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return 0 if args.mode == "plan" or result["transport_complete"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
