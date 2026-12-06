"""Retain and verify bounded IEX quote, bar and bar revision receipts."""

import asyncio
import json
from collections import Counter
from datetime import date

import observe_eia_release_quotes as market
import pandas as pd
from observe_employment_iex_quotes import capture_quote_window
from opening_receipt_publication import publish_timed_report, read_timed_report
from public_http_receipt import stamp

from tradingbuddy.data.alpaca import Credentials


def read_coverage(attempt, slot, *, preflight=False, captured_by=None):
    report, evidence = market.verify(
        attempt,
        slot,
        preflight=preflight,
        captured_by=captured_by,
        symbols=tuple(slot["symbols"]),
        checkpoint_minutes=(),
        allow_supplemental=False,
    )
    bars = report.pop("completed_bars_after_capture", None)
    report.pop("checkpoints", None)
    if report["status"] in {"observed", "subscription_acknowledged"} and (
        report.get("capture_channels") != ["quotes", "bars", "updatedBars"]
    ):
        raise ValueError("The IEX market capture requires quotes and both bar channels")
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


def capture(attempt, slot, *, preflight=False):
    asyncio.run(
        capture_quote_window(
            attempt,
            Credentials.from_environment(),
            date.fromisoformat(slot["session_date_et"]),
            stamp(slot["start_utc"]),
            stamp(slot["end_utc"]),
            preflight=preflight,
            symbols=tuple(slot["symbols"]),
            include_bars=True,
            grace=market.BAR_GRACE,
        )
    )
    report, _ = read_coverage(attempt, slot, preflight=preflight)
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
        raise ValueError("IEX coverage report disagrees with the recorded market window")
    return {
        **result,
        "available_at_utc": available.isoformat(),
        "as_of_utc": cutoff.isoformat(),
    }, evidence


def minute_coverage(slot, evidence):
    start, end = (pd.Timestamp(slot[key]) for key in ("start_utc", "end_utc"))
    symbols = tuple(slot["symbols"])
    for cutoff in pd.date_range(start, end, freq="min", inclusive="right"):
        snapshot = market.market_checkpoint(evidence, start, end, cutoff, symbols=symbols)
        yield (
            cutoff,
            {
                "cutoff_utc": cutoff.isoformat(),
                "quote_coverage": snapshot["quotes"],
                "completed_bar_coverage": {
                    symbol: {
                        "expected_minutes": grid["expected_minutes"],
                        "available_minutes": grid["available_minutes"],
                        "gaps": [row for row in grid["minutes"] if row["status"] != "available"],
                    }
                    for symbol, grid in snapshot["completed_bars"].items()
                },
            },
        )
