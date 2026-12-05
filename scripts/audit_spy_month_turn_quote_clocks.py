"""Audit historical SPY quote events before the month-turn closing clocks."""

import argparse
import json
from collections import Counter
from datetime import time
from decimal import Decimal
from pathlib import Path
from statistics import median

import pandas as pd
from audit_spy_historical_cutoffs import bound_json
from audit_spy_month_turn_coverage import ARCHIVE as COVERAGE_ARCHIVE
from audit_spy_month_turn_coverage import SYMBOL
from audit_xlf_basket_quotes import quote_history
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-month-turn-quote-clocks-v1")
COVERAGE_SHA256 = "a6e2e2bc8bb3d84e19b861c3f46ebae6e4fc4bd1a583dbc7b8b8e7df0203e7e4"
NEW_YORK = "America/New_York"
BROKER_REFERENCE = "broker_reference"
VENUE_FREEZE = "venue_freeze"
CLOCKS = {BROKER_REFERENCE: 10, VENUE_FREEZE: 1}
LOOKBACK = pd.Timedelta(seconds=5)
TICK = pd.Timedelta(nanoseconds=1)


def endpoint_grid(coverage):
    if (
        coverage["scope"] != "spy_month_turn_calendar_and_close_coverage"
        or coverage["symbol"] != SYMBOL
    ):
        raise ValueError("Unexpected month-turn coverage source")
    closes, pairs = {}, {}
    for split, split_report in coverage["approved_splits"].items():
        pairs[split] = {}
        for month_end, pair in split_report["month_end_sessions"].items():
            if pair["status"] != "within_scope":
                continue
            endpoints = {}
            for arm in ("turn", "control"):
                for side in ("entry", "exit"):
                    day = pair[arm][f"{side}_session_et"]
                    close = pd.Timestamp(pair[arm][f"{side}_close_utc"])
                    if close.tz_convert(NEW_YORK).date().isoformat() != day:
                        raise ValueError("Month-turn close is outside its New York session date")
                    if closes.setdefault(day, close) != close:
                        raise ValueError("Month-turn pair has conflicting close times")
                    endpoints[f"{arm}_{side}"] = day
            pairs[split][month_end] = endpoints
    return closes, pairs


def clock_windows(close):
    local_close = close.tz_convert(NEW_YORK).time()
    if local_close not in (time(13), time(16)):
        raise ValueError("Expected a regular or shortened SPY close")
    return {
        name: (
            close - pd.Timedelta(minutes=offset),
            "shortened_session_unverified"
            if name == BROKER_REFERENCE and local_close != time(16)
            else "published_clock",
        )
        for name, offset in CLOCKS.items()
    }


def window_quotes(path, cutoff, basis, client):
    rows, proof = quote_history(
        path, (SYMBOL,), cutoff - TICK, "sip", client, lookback=LOOKBACK - TICK
    )
    status = proof["statuses"][SYMBOL]
    spread = None
    if status["status"] == "two_sided":
        latest = rows[SYMBOL][-1][1]
        bid, ask = (Decimal(str(latest[side])) for side in ("bp", "ap"))
        spread = float(20000 * (ask - bid) / (bid + ask))
    event = status.get("latest_event_at_utc")
    return {
        "window_start_utc": (cutoff - LOOKBACK).isoformat(),
        "cutoff_exclusive_utc": cutoff.isoformat(),
        "cutoff_basis": basis,
        **status,
        "event_age_ns": (cutoff - pd.Timestamp(event)).value if event else None,
        "spread_bps": round(spread, 6) if spread is not None else None,
        "archive_sha256": proof["receipt_sha256"],
        "page_count": proof["page_count"],
        "page_receipts_utc": [stamp.isoformat() for stamp in proof["retrieved_at_utc"]],
    }


def pair_counts(pairs, sessions):
    counts = Counter()
    for endpoints in pairs.values():
        counts["calendar_pairs"] += 1
        for clock in CLOCKS:
            quotes = [sessions[day][clock] for day in endpoints.values()]
            if all(mark["status"] == "two_sided" for mark in quotes):
                counts[f"two_sided_at_{clock}"] += 1
                if all(mark["cutoff_basis"] == "published_clock" for mark in quotes):
                    counts[f"two_sided_at_published_{clock}"] += 1
    return dict(counts)


def audit(root, client=None):
    archive = root / ARCHIVE
    coverage = bound_json(root, COVERAGE_ARCHIVE / "coverage.json", COVERAGE_SHA256)
    closes, pairs = endpoint_grid(coverage)
    sessions = {}
    for day, close in sorted(closes.items()):
        sessions[day] = {
            name: window_quotes(checked_path(archive / day / f"{name}.json"), cutoff, basis, client)
            for name, (cutoff, basis) in clock_windows(close).items()
        }
    summaries = {}
    for clock in CLOCKS:
        quotes = [day[clock] for day in sessions.values()]
        usable = [row for row in quotes if row["status"] == "two_sided"]
        summaries[clock] = {
            "event_status_counts": dict(Counter(row["status"] for row in quotes)),
            "published_clock_endpoints": sum(
                row["cutoff_basis"] == "published_clock" for row in quotes
            ),
            "median_two_sided_spread_bps": median(row["spread_bps"] for row in usable)
            if usable
            else None,
            "max_two_sided_event_age_ns": max(
                (row["event_age_ns"] for row in usable), default=None
            ),
        }
    return {
        "scope": "spy_month_turn_historical_quote_clock_coverage",
        "symbol": SYMBOL,
        "feed": "sip",
        "original_local_receipt_times": "unknown",
        "month_turn_coverage_sha256": COVERAGE_SHA256,
        "clocks": summaries,
        "split_pair_counts": {
            split: pair_counts(group, sessions) for split, group in pairs.items()
        },
        "endpoints": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--fetch", action="store_true", help="retrieve missing historical SIP quotes"
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(root, client)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
