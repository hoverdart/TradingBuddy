"""Collect and compare original SPY and XLF IEX receipts on fixed Friday pairs."""

import argparse
import asyncio
import json
from datetime import date
from hashlib import sha256
from pathlib import Path

import observe_employment_iex_quotes as stream
from audit_expiration_close_quotes import SYMBOLS, WINDOWS, checked, session_windows
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, stamp
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/expiration-close-iex-receipts-v1")
DEFAULT_PAIR = "2026-12"
PAIRS = {
    DEFAULT_PAIR: {
        date(2026, 12, 11): "comparison_friday",
        date(2026, 12, 18): "standard_monthly_expiration_with_coincident_events",
    },
    "2027-02": {
        date(2027, 2, 12): "comparison_friday",
        date(2027, 2, 19): "standard_monthly_expiration",
    },
}
SESSIONS = {day: role for pair in PAIRS.values() for day, role in pair.items()}
READ_ERRORS = (OSError, KeyError, RuntimeError, TypeError, ValueError)


def bounds(session, window):
    if session not in SESSIONS:
        raise ValueError("Use a registered Friday observation")
    start, end = session_windows(session)[window]
    return start.to_pydatetime(), end.to_pydatetime()


def plan(session, window):
    start, end = bounds(session, window)
    return {
        "session_date_et": session.isoformat(),
        "session_role": SESSIONS[session],
        "window": window,
        "scheduled_launch_utc": (start - 2 * stream.WINDOW).isoformat(),
        "capture_start_utc": (start - stream.WINDOW).isoformat(),
        "measured_minute_start_utc": start.isoformat(),
        "measured_minute_end_utc": end.isoformat(),
        "observe_through_utc": (end + stream.GRACE).isoformat(),
    }


def capture(root, session, window, expected):
    start, end = bounds(session, window)
    if start != expected:
        raise ValueError("The requested start disagrees with the exchange calendar")
    attempt = checked(root / ARCHIVE / session.isoformat() / window)
    asyncio.run(
        stream.capture_quote_window(
            attempt, Credentials.from_environment(), session, start - stream.WINDOW, end
        )
    )


def read_window(root, session, window, as_of):
    timing = plan(session, window)
    if as_of < stamp(timing["observe_through_utc"]):
        return {**timing, "status": "pending"}

    attempt = checked(root / ARCHIVE / session.isoformat() / window)
    try:
        raw = safe_read(attempt / "manifest.json")
    except FileNotFoundError:
        return {**timing, "status": "no_completed_receipt"}

    manifest = json.loads(raw)
    finished = stamp(manifest["finished_at"])
    if finished > as_of:
        return {**timing, "status": "no_completed_receipt"}
    if manifest["mode"] != "capture" or manifest.get("requested_statuses"):
        raise ValueError("Expected an original quote-only market capture")
    for manifest_field, plan_field in (
        ("window_start_at", "capture_start_utc"),
        ("window_end_at", "measured_minute_end_utc"),
    ):
        if stamp(manifest[manifest_field]) != stamp(timing[plan_field]):
            raise ValueError("Archived IEX study window disagrees with the exchange calendar")
    report = stream.verify_quote_window(
        attempt,
        session,
        stamp(timing["measured_minute_start_utc"]),
        include_receipt_cadence=True,
        include_quote_age=True,
        include_second_spreads=True,
    )
    if safe_read(attempt / "manifest.json") != raw:
        raise ValueError("Manifest changed during expiration quote replay")
    evidence = {
        **timing,
        "finished_at_utc": finished.isoformat(),
        "manifest_sha256": sha256(raw).hexdigest(),
        "frames_sha256": report["frames_sha256"],
    }
    if not report["transport_complete"]:
        return {**evidence, "status": "incomplete", "interruption": report["interruption"]}
    cadence = report["receipt_cadence"]["symbols"]
    return {
        **evidence,
        "status": "verified",
        "symbols": {
            symbol: {
                "spread_sampling": item["received_by_event_second_end"]["after"],
                "receipt_cadence": cadence[symbol]["after"],
            }
            for symbol, item in report["symbols"].items()
        },
    }


def compare(sessions, pair=DEFAULT_PAIR):
    changes = {}
    for day in PAIRS[pair]:
        session = day.isoformat()
        windows = sessions[session]
        earlier, final = (windows[name] for name in WINDOWS)
        if earlier["status"] != "verified" or final["status"] != "verified":
            continue
        change_by_symbol = {}
        for symbol in SYMBOLS:
            before, after = (
                window["symbols"][symbol]["spread_sampling"]["median_by_second_bps"]
                for window in (earlier, final)
            )
            if before is not None and after is not None:
                change_by_symbol[symbol] = round(after - before, 6)
        changes[session] = change_by_symbol
    earlier, later = (changes.get(session.isoformat(), {}) for session in PAIRS[pair])
    return {
        "final_minus_reference_spread_bps_by_session": changes,
        "expiration_minus_comparison_spread_change_bps": {
            symbol: round(later[symbol] - earlier[symbol], 6)
            for symbol in SYMBOLS
            if symbol in earlier and symbol in later
        },
    }


def audit(root, at, *, pair=DEFAULT_PAIR):
    sessions = {}
    for day in PAIRS[pair]:
        sessions[day.isoformat()] = windows = {}
        for window in WINDOWS:
            try:
                windows[window] = read_window(root, day, window, at)
            except READ_ERRORS as error:
                windows[window] = {
                    **plan(day, window),
                    "status": "unverifiable",
                    "reason": str(error),
                }
    return {
        "scope": "expiration_close_original_iex_quote_receipts",
        "as_of_utc": at.isoformat(),
        "feed": "iex",
        **({"pair": pair} if pair != DEFAULT_PAIR else {}),
        "sessions": sessions,
        **compare(sessions, pair),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "capture", "audit"))
    parser.add_argument("--session", type=date.fromisoformat, choices=SESSIONS)
    parser.add_argument("--window", choices=WINDOWS)
    parser.add_argument("--pair", choices=PAIRS, default=DEFAULT_PAIR)
    parser.add_argument("--expected-at", type=stamp)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if args.mode != "audit" and (args.session is None or args.window is None):
        parser.error("The window and session are required for planning and capture")
    if (args.mode == "capture") != (args.expected_at is not None):
        parser.error("Capture requires the expected measured minute start")
    if args.mode != "audit" and (
        args.as_of is not None or args.retain or args.pair != DEFAULT_PAIR
    ):
        parser.error("Only the audit accepts a pair, a receipt cutoff or a retained report")
    if args.mode == "audit" and (args.session is not None or args.window is not None):
        parser.error("Audit uses the fixed Friday pair and both windows")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        now = now_utc()
        if args.as_of is not None and args.as_of > now:
            raise ValueError("The receipt cutoff cannot be in the future")
        if args.mode == "plan":
            result = plan(args.session, args.window)
        elif args.mode == "capture":
            capture(root, args.session, args.window, args.expected_at)
            result = read_window(root, args.session, args.window, now_utc())
        else:
            at = args.as_of or now
            result = audit(root, at, pair=args.pair)
            if args.retain:
                folder = root / ARCHIVE / "reports"
                if args.pair != DEFAULT_PAIR:
                    folder /= args.pair
                publish(checked(folder / f"{at:%Y%m%dT%H%M%S%fZ}.json"), result)
    except READ_ERRORS as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    if args.mode == "audit":
        return (
            3
            if any(
                window["status"] not in {"pending", "verified"}
                for windows in result["sessions"].values()
                for window in windows.values()
            )
            else 0
        )
    return 3 if args.mode == "capture" and result["status"] != "verified" else 0


if __name__ == "__main__":
    raise SystemExit(main())
