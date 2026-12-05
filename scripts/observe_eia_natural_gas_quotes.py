"""Collect and align receipt-timed IEX quotes for the EIA natural gas release pilot."""

import argparse
import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

import observe_eia_natural_gas_storage as gas
import observe_eia_release_quotes as market
import observe_employment_iex_quotes as stream
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, now_utc
from public_http_receipt import stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/eia-natural-gas-iex-observer-v1")
SYMBOLS = ("FCG", "XLE", "SPY")
COMPARISON = date(2026, 12, 7)
AFTER = timedelta(minutes=10)
MINUTE = timedelta(minutes=1)
UNREADABLE = (IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError)


def plan():
    slots = {}
    protected = market.plan()
    for role, day in (("comparison", COMPARISON), ("release", gas.RELEASE)):
        mark = gas.MARK - timedelta(days=(gas.RELEASE - day).days)
        start, end = mark - MINUTE, mark + AFTER
        (session,) = schedule(str(day), str(day)).itertuples()
        if not (
            session.close - session.open == timedelta(hours=6, minutes=30)
            and session.open <= start - MINUTE < end + stream.GRACE <= session.close
        ):
            raise ValueError(f"Natural gas observation is outside the full NYSE session on {day}")
        if day in protected:
            raise ValueError(f"Natural gas observation would overlap the crude oil pilot on {day}")
        slots[role] = {
            "role": role,
            "session_date_et": str(day),
            "reference_release_date_et": str(gas.RELEASE),
            "mark_utc": mark.isoformat(),
            "launch_utc": (start - MINUTE).isoformat(),
            "start_utc": start.isoformat(),
            "end_utc": end.isoformat(),
        }
    return slots


def markets(root, slots, as_of):
    reports, evidence = {}, {}
    for role, slot in slots.items():
        if as_of < stamp(slot["end_utc"]) + stream.GRACE:
            reports[role] = {**slot, "status": "pending"}
            continue
        attempt = checked(root / ARCHIVE / slot["session_date_et"])
        try:
            report, records = market.verify(
                attempt, slot, captured_by=as_of, symbols=SYMBOLS, quote_only=True
            )
        except UNREADABLE as error:
            reports[role] = {**slot, "status": "invalid_archive", "reason": str(error)}
            continue
        reports[role] = report
        if records is not None:
            evidence[role] = records[0]
            mark = pd.Timestamp(slot["mark_utc"])
            report["checkpoints"] = {
                str(minute): {
                    "cutoff_utc": (mark + minute * MINUTE).isoformat(),
                    "quotes": market.checkpoint(records[0], mark + minute * MINUTE),
                }
                for minute in range(int(AFTER / MINUTE) + 1)
            }
    return reports, evidence


def matched_quotes(slots, quotes, first):
    if first is None:
        return {"status": "no_verified_publisher_in_window"}
    if set(quotes) != set(slots):
        return {"status": "missing_market_archive"}
    available = pd.Timestamp(first["available_at_utc"])
    offset = available - pd.Timestamp(slots["release"]["mark_utc"])
    if not timedelta() <= offset <= AFTER - 2 * MINUTE:
        return {"status": "matched_window_outside_capture"}
    windows = {}
    for role, slot in slots.items():
        anchor = pd.Timestamp(slot["mark_utc"]) + offset
        windows[role] = {}
        for lag in (0, 1, 2):
            cutoff = anchor + lag * MINUTE
            windows[role][str(lag)] = {
                "cutoff_utc": cutoff.isoformat(),
                "quotes": market.checkpoint(quotes[role], cutoff),
            }
    return {
        "status": "projected",
        "publisher_archive_sha256": first["archive_sha256"],
        "publisher_available_at_utc": available.isoformat(),
        "windows": windows,
    }


def audit(root, slots, as_of):
    reports, quotes = markets(root, slots, as_of)
    publisher = gas.replay(root / gas.ARCHIVE / "scheduled" / str(gas.RELEASE), as_of)
    return {
        "scope": "eia_natural_gas_market_receipt_coverage_v1",
        "feed": "iex",
        "symbols": SYMBOLS,
        "as_of_utc": as_of.isoformat(),
        "sessions": reports,
        "publisher_matched": matched_quotes(slots, quotes, publisher["first_verified_within_slot"]),
    }


async def capture(attempt, slot, *, preflight):
    await stream.capture_quote_window(
        attempt,
        Credentials.from_environment(),
        date.fromisoformat(slot["session_date_et"]),
        stamp(slot["start_utc"]),
        stamp(slot["end_utc"]),
        preflight=preflight,
        symbols=SYMBOLS,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    if args.mode != "status" and args.as_of is not None:
        parser.error("--as-of applies to status only")
    try:
        slots = plan()
        root = _check(args.root, collection=True)
        clock = now_utc()
        if args.mode == "plan":
            report = slots
        elif args.mode == "preflight":
            slot = slots["comparison"]
            attempt = checked(root / ARCHIVE / "preflight" / f"{clock:%Y%m%dT%H%M%S%fZ}")
            asyncio.run(capture(attempt, slot, preflight=True))
            transport, _ = market.verify(
                attempt, slot, preflight=True, symbols=SYMBOLS, quote_only=True
            )
            report = {**transport, "archive": attempt.name}
        elif args.mode == "run-due":
            for slot in slots.values():
                start = stamp(slot["start_utc"])
                if start - stream.START_LEAD <= clock < start:
                    attempt = checked(root / ARCHIVE / slot["session_date_et"])
                    if not attempt.exists():
                        asyncio.run(capture(attempt, slot, preflight=False))
                    break
            else:
                print(json.dumps({"status": "outside_capture_window"}))
                return
            report = audit(root, slots, now_utc())
        else:
            report = audit(root, slots, args.as_of or clock)
        print(json.dumps(report, indent=2, allow_nan=False))
    except UNREADABLE as error:
        parser.error(str(error))
    if args.mode == "preflight" and report["status"] != "subscription_acknowledged":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
