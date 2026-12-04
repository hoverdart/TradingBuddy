"""Check data coverage for a monthly SPY volatility-sizing proposal."""

import argparse
import json
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
from audit_sector_distributions import issuer_payments
from audit_sector_high_coverage import action_inventory, adjustment_type, daily_evidence, day_label
from audit_sector_monthly_coverage import monthly_clocks
from check_sector_data_pilot import archived_pages, bar_status, market_rows, quote_status
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-monthly-volatility-inputs-v1")
SYMBOL = "SPY"
START, LAST_FORMATION, LAST_EXECUTION_MONTH = "2018-11-30", "2019-11-30", "2019-12-31"
SOURCE = {"symbols": SYMBOL, "feed": "sip", "sort": "asc", "limit": 10000, "asof": "-"}


def daily_requests():
    common = {
        **SOURCE,
        "start": day_label(pd.Timestamp(START)).isoformat(),
        "end": day_label(pd.Timestamp(LAST_FORMATION)).isoformat(),
        "timeframe": "1Day",
    }
    for adjustment in ("raw", "split"):
        yield adjustment, {**common, "adjustment": adjustment}


def execution_requests(mark):
    start = mark.isoformat()
    yield "bars", {**SOURCE, "start": start, "end": start, "timeframe": "1Min", "adjustment": "raw"}
    yield "quotes", {**SOURCE, "start": start, "end": (mark + pd.Timedelta(seconds=5)).isoformat()}


def formation_windows(calendar, clocks):
    months = calendar.index.to_period("M")
    windows = {}
    for day in clocks:
        month = pd.Period(day, freq="M") - 1
        sessions = calendar.index[months == month]
        earlier = calendar.index[months == month - 1]
        if sessions.empty or earlier.empty:
            raise ValueError(f"Incomplete calendar around {day}")
        preceding = earlier[-1]
        dates = (str(preceding.date()), *(str(session.date()) for session in sessions))
        windows[day] = dates
    return windows


def distributions(payloads, issuer):
    vendor = {}
    for payload in payloads:
        for rows in payload["corporate_actions"].values():
            if any(row["symbol"] != SYMBOL for row in rows):
                raise ValueError("Unexpected action symbol")
        for row in payload["corporate_actions"].get("cash_dividends", []):
            ex = date.fromisoformat(row["ex_date"]).isoformat()
            rate = Decimal(str(row["rate"]))
            if (
                ex in vendor
                or not START <= ex <= LAST_EXECUTION_MONTH
                or not rate.is_finite()
                or rate <= 0
            ):
                raise ValueError("Invalid or ambiguous SPY cash distribution")
            vendor[ex] = {"rate": rate, "payable": row.get("payable_date") or row.get("pay_date")}
    return {
        **action_inventory(payloads),
        "issuer_only": sorted(issuer.keys() - vendor.keys()),
        "vendor_only": sorted(vendor.keys() - issuer.keys()),
        "matched_ex_dates": {
            day: {
                "exact_amount_match": vendor[day]["rate"] == issuer[day][1],
                "issuer_payable_date": issuer[day][0],
                "vendor_payable_date_status": (
                    "missing"
                    if vendor[day]["payable"] is None
                    else "matches"
                    if vendor[day]["payable"] == issuer[day][0]
                    else "differs"
                ),
            }
            for day in sorted(vendor.keys() & issuer.keys())
        },
    }


def audit(root, client=None):
    root = _check(root, collection=True)
    if "quarantine" not in root.parts:
        raise ValueError("SPY input evidence belongs in quarantine")
    hashes = {}

    def pages(name, kind, params, *, parse_float=float):
        path = checked_path(root / f"{name}.json")
        result = list(archived_pages(path, kind, params, client, parse_float=parse_float))
        hashes[name] = sha256(path)
        return result

    calendar = schedule(START, LAST_FORMATION)
    expected = {day_label(day): str(day.date()) for day in calendar.index}
    flags, closes = {}, {}
    for name, params in daily_requests():
        rows = market_rows(pages(name, "bars", params), "bars", symbols=(SYMBOL,))
        flags[name], closes[name] = daily_evidence(rows[SYMBOL], expected)
    adjustment = (
        adjustment_type(closes["raw"], closes["split"])
        if all(len(rows) == len(expected) for rows in closes.values())
        else "unavailable"
    )

    issuer_path = checked_path(root / "issuer.json")
    issuer = issuer_payments(
        SYMBOL, issuer_path, client is not None, start=START, end=LAST_EXECUTION_MONTH
    )
    hashes["issuer"] = sha256(issuer_path)
    actions = distributions(
        pages(
            "actions",
            "corporate_actions",
            {"symbols": SYMBOL, "start": START, "end": LAST_EXECUTION_MONTH},
            parse_float=Decimal,
        ),
        issuer,
    )

    clocks = monthly_clocks()
    decisions = {}
    for day, dates in formation_windows(calendar, clocks).items():
        mark = clocks[day][0]
        evidence = {
            kind: market_rows(pages(f"{day}-{kind}", kind, params), kind, symbols=(SYMBOL,))[SYMBOL]
            for kind, params in execution_requests(mark)
        }
        decisions[day] = {
            "preceding_session_et": dates[0],
            "formation_first_session_et": dates[1],
            "formation_last_session_et": dates[-1],
            "formation_sessions_expected": len(dates) - 1,
            "required_close_failures": {
                name: {day: status[day] for day in dates if status[day] != "present"}
                for name, status in flags.items()
            },
            "opening_mark_utc": mark.isoformat(),
            "exact_minute": bar_status(evidence["bars"], mark, "o"),
            "first_quote_in_five_seconds": quote_status(evidence["quotes"], mark),
        }
    return {
        "scope": "historical_input_coverage",
        "symbol": SYMBOL,
        "data_feed": "sip",
        "original_receipt_times": "unknown",
        "close_labels_expected": len(expected),
        "daily_close_counts": {
            name: dict(Counter(values.values())) for name, values in flags.items()
        },
        "close_scaling": adjustment,
        "actions": actions,
        "decisions": decisions,
        "source_hashes": hashes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing SPY archives")
    args = parser.parse_args()
    try:
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(ARCHIVE, client)
        publish(checked_path(_check(ARCHIVE, collection=True) / "coverage.json"), report)
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
