"""Check daily inputs for a sector 52-week-high proposal without computing the signal."""

import argparse
import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

import pandas as pd
from audit_sector_monthly_coverage import ARCHIVE as MONTHLY
from audit_sector_spread_funding import COVERAGE_HASH
from check_sector_data_pilot import (
    NEW_YORK,
    SYMBOLS,
    archived_pages,
    bar_status,
    market_rows,
)
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-52-week-coverage-v1")
START, END = "2018-07-01", "2019-11-30"
FIRST_MONTH, LAST_MONTH = "2019-07", "2019-12"
UNIT_ACTIONS = {"forward_splits", "reverse_splits", "unit_splits", "spin_offs"}
RELATIVE_TOLERANCE = Fraction("0.001")


def formation_windows():
    calendar = schedule(START, "2019-12-31")
    months = calendar.index.to_period("M")
    return {
        str(calendar.index[months == month][0].date()): calendar.index[
            (months >= month - 12) & (months < month)
        ]
        for month in pd.period_range(FIRST_MONTH, LAST_MONTH, freq="M")
    }


def day_label(session):
    return session.tz_localize(NEW_YORK).tz_convert("UTC")


def source_requests():
    symbols = ",".join(SYMBOLS)
    bounds = {"start": START, "end": END}
    common = {
        "symbols": symbols,
        "start": day_label(pd.Timestamp(START)).isoformat(),
        "end": day_label(pd.Timestamp(END)).isoformat(),
        "feed": "sip",
        "timeframe": "1Day",
        "sort": "asc",
        "asof": "-",
        "limit": 10000,
    }
    for adjustment in ("raw", "split"):
        yield adjustment, "bars", {**common, "adjustment": adjustment}
    yield "actions", "corporate_actions", {"symbols": symbols, **bounds}


def daily_evidence(rows, expected):
    if any(stamp not in expected for stamp, _ in rows):
        raise ValueError("Daily bar does not match a scheduled New York date label")
    buckets = defaultdict(list)
    for stamp, row in rows:
        buckets[stamp].append((stamp, row))
    statuses = {day: bar_status(buckets[stamp], stamp, "c") for stamp, day in expected.items()}
    valid_closes = {
        day: Fraction(str(buckets[stamp][0][1]["c"]))
        for stamp, day in expected.items()
        if statuses[day] == "present"
    }
    return statuses, valid_closes


def adjustment_type(raw, split):
    if not raw or raw.keys() != split.keys():
        return "unavailable"
    scales = [raw[day] / split[day] for day in raw]
    if all(scale == 1 for scale in scales):
        return "identical"
    if max(scales) - min(scales) <= min(scales) * RELATIVE_TOLERANCE:
        return "uniform_nonunit_within_tolerance"
    return "nonuniform"


def action_inventory(payloads):
    counts, unit_actions = Counter(), []
    for payload in payloads:
        for kind, rows in payload["corporate_actions"].items():
            counts[kind] += len(rows)
            if kind in UNIT_ACTIONS:
                unit_actions.extend(
                    {"kind": kind, "symbol": row.get("symbol"), "ex_date": row.get("ex_date")}
                    for row in rows
                )
    return {"counts": dict(counts), "unit_actions": unit_actions}


def verify_execution_archive(path):
    path = checked_path(path)
    if sha256(path) != COVERAGE_HASH:
        raise ValueError("Changed 2019 monthly execution coverage")
    return json.loads(path.read_bytes())["decisions"]


def audit(root, monthly, client=None):
    root, monthly = (_check(path, collection=True) for path in (root, monthly))
    if root == monthly or "quarantine" not in root.parts:
        raise ValueError("Use a separate quarantine archive for the high-coverage audit")
    execution = verify_execution_archive(monthly / "coverage.json")
    expected = {day_label(day): str(day.date()) for day in schedule(START, END).index}
    payloads, sources = {}, {}
    for name, kind, request in source_requests():
        path = checked_path(root / f"{name}.json")
        payloads[name] = list(archived_pages(path, kind, request, client))
        sources[name] = sha256(path)

    status, closes = {}, {}
    for name in ("raw", "split"):
        rows = market_rows(payloads[name], "bars")
        status[name], closes[name] = {}, {}
        for symbol in SYMBOLS:
            status[name][symbol], closes[name][symbol] = daily_evidence(rows[symbol], expected)
    decisions = {}
    for day, window in formation_windows().items():
        days = tuple(str(stamp.date()) for stamp in window)
        coverage = {
            name: {
                symbol: {
                    key: status[name][symbol][key]
                    for key in days
                    if key not in closes[name][symbol]
                }
                for symbol in SYMBOLS
            }
            for name in ("raw", "split")
        }
        decisions[day] = {
            "formation_first_session_et": days[0],
            "formation_last_session_et": days[-1],
            "daily_closes_expected_per_fund": len(days),
            "coverage_failures": coverage,
            "execution_minute_complete": all(
                value == "present" for value in execution[day]["minute"].values()
            ),
            "execution_quote_complete": {
                seconds: row["all_present"]
                for seconds, row in execution[day]["quote_cutoffs"].items()
            },
        }
    return {
        "scope": "historical_input_coverage",
        "session_count": len(expected),
        "feed": "sip",
        "original_receipt_times": "unknown",
        "source_hashes": sources,
        "daily_status_counts": {
            name: dict(Counter(flag for rows in symbols.values() for flag in rows.values()))
            for name, symbols in status.items()
        },
        "close_scaling": {
            symbol: adjustment_type(closes["raw"][symbol], closes["split"][symbol])
            if len(closes["raw"][symbol]) == len(expected)
            else "unavailable"
            for symbol in SYMBOLS
        },
        "vendor_actions": action_inventory(payloads["actions"]),
        "decisions": decisions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing source archives")
    args = parser.parse_args()
    try:
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(ARCHIVE, MONTHLY, client)
        publish(checked_path(_check(ARCHIVE, collection=True) / "coverage.json"), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
