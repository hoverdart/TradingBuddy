"""Collect December Census release-day XLY and SPY opening input coverage on IEX."""

import argparse
import asyncio
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
from tempfile import mkdtemp

import observe_eia_release_quotes as market
from check_forward_coverage import DEFAULT_ROOT
from observe_employment_iex_quotes import capture_quote_window
from observe_marts_release import ARCHIVE, RELEASE
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from probe_alpaca_stream import RESEARCH_MINUTES
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule

SYMBOLS = ("XLY", "SPY")
SESSION = RELEASE.date()
MINUTE = timedelta(minutes=1)


def plan():
    (session,) = schedule(str(SESSION), str(SESSION)).itertuples()
    start = session.open.to_pydatetime()
    end = start + RESEARCH_MINUTES * MINUTE
    if end + market.BAR_GRACE >= stamp(market.plan()[SESSION]["launch_utc"]):
        raise ValueError("The retail opening capture would overlap the EIA IEX collector")
    return {
        "session_date_et": SESSION.isoformat(),
        "launch_utc": (start - MINUTE).isoformat(),
        "mark_utc": start.isoformat(),
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "capture_deadline_utc": (end + market.BAR_GRACE).isoformat(),
        "symbols": list(SYMBOLS),
    }


def read_coverage(attempt, slot, *, preflight=False, captured_by=None):
    report, evidence = market.verify(
        attempt,
        slot,
        preflight=preflight,
        captured_by=captured_by,
        symbols=SYMBOLS,
        checkpoint_minutes=(),
        allow_supplemental=False,
    )
    bars = report.pop("completed_bars_after_capture", None)
    report.pop("checkpoints", None)
    if report["status"] in {"observed", "subscription_acknowledged"} and (
        report.get("capture_channels") != ["quotes", "bars", "updatedBars"]
    ):
        raise ValueError("The Census opening capture requires quotes and both bar channels")
    if bars is not None:
        report["bar_coverage"] = {
            symbol: {
                "expected_minutes": row["expected_minutes"],
                "available_minutes": row["available_minutes"],
                "statuses": dict(Counter(minute["status"] for minute in row["minutes"])),
            }
            for symbol, row in bars.items()
        }
    return report, evidence


def coverage(attempt, slot, *, preflight=False):
    report, _ = read_coverage(attempt, slot, preflight=preflight)
    return report


def capture(attempt, slot, *, preflight=False):
    asyncio.run(
        capture_quote_window(
            attempt,
            Credentials.from_environment(),
            SESSION,
            stamp(slot["start_utc"]),
            stamp(slot["end_utc"]),
            preflight=preflight,
            symbols=SYMBOLS,
            include_bars=True,
            grace=market.BAR_GRACE,
        )
    )
    report = coverage(attempt, slot, preflight=preflight)
    publish_timed_report(attempt / "coverage.json", report)
    return report


def run_due(attempt, slot, clock):
    if not stamp(slot["launch_utc"]) <= clock < stamp(slot["start_utc"]):
        return {"status": "outside_capture_window"}
    try:
        return capture(attempt, slot)
    except FileExistsError:
        return {"status": "attempt_already_started"}


def read_observation(attempt, slot, cutoff):
    published = read_timed_report(attempt / "coverage.json", cutoff)
    if published is None:
        state = "pending" if cutoff <= stamp(slot["capture_deadline_utc"]) else "unverified"
        return {**slot, "status": state, "as_of_utc": cutoff.isoformat()}, None
    raw, available = published
    result = json.loads(raw)
    expected, evidence = read_coverage(attempt, slot, captured_by=available)
    if result != expected:
        raise ValueError("Census opening report disagrees with the recorded market window")
    return {
        **result,
        "available_at_utc": available.isoformat(),
        "as_of_utc": cutoff.isoformat(),
    }, evidence


def status(attempt, slot, cutoff):
    report, _ = read_observation(attempt, slot, cutoff)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    if args.as_of is not None and args.mode != "status":
        parser.error("--as-of applies to status only")
    try:
        slot = plan()
        root = checked(_check(args.root, collection=True) / ARCHIVE / "opening-iex")
        attempt = checked(root / "scheduled" / str(SESSION))
        if args.mode == "plan":
            report = slot
        elif args.mode == "preflight":
            parent = checked(root / "preflight")
            parent.mkdir(parents=True, exist_ok=True)
            folder = Path(mkdtemp(dir=parent))
            report = {**capture(folder / "capture", slot, preflight=True), "archive": folder.name}
        elif args.mode == "run-due":
            report = run_due(attempt, slot, now_utc())
        else:
            report = status(attempt, slot, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "subscription_acknowledged")
    except (IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
