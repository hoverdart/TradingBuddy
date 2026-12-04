"""Describe archived SIP spreads, displayed depth and equal-weight lot funding."""

import json
from fractions import Fraction
from math import ceil
from pathlib import Path
from statistics import median

import pandas as pd
from audit_sector_monthly_coverage import ARCHIVE as MONTHLY
from audit_sector_monthly_coverage import monthly_clocks, quote_checks
from check_sector_data_pilot import ARCHIVE as PILOT
from check_sector_data_pilot import SYMBOLS, archived_pages, market_rows, requests_for
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-spread-funding-v1")
COVERAGE_HASH = "701ced877904c8aa34877103828aaabab71dea32aaf64d4946551d01b33b1739"
CASH = 1000
SHARES_PER_LOT = 100


def selected_quotes(rows, mark, known_cutoffs):
    if quote_checks(rows, mark) != known_cutoffs:
        raise ValueError("Quote tape disagrees with the bound monthly coverage")
    evidence = {}
    for second, record in known_cutoffs.items():
        quotes = {}
        for symbol, item in record["symbols"].items():
            if item["status"] != "present":
                continue
            stamp = pd.Timestamp(item["event_at_utc"])
            quotes[symbol] = next(row for event, row in rows[symbol] if event == stamp)
        evidence[second] = quotes
    return evidence


def quote_evidence(rows, mark, known_cutoffs):
    return {
        second: describe_snapshot(quotes)
        for second, quotes in selected_quotes(rows, mark, known_cutoffs).items()
    }


def describe_snapshot(quotes):
    asks = {}
    spreads = {}
    for symbol, quote in quotes.items():
        bid, ask = (Fraction(str(quote[name])) for name in ("bp", "ap"))
        bid_lots, ask_lots = (quote[field] for field in ("bs", "as"))
        if any(type(count) is not int or count <= 0 for count in (bid_lots, ask_lots)):
            raise ValueError(f"Nonintegral or nonpositive historical lot count for {symbol}")
        spreads[symbol] = {
            "spread_bps": float(20_000 * (ask - bid) / (ask + bid)),
            "bid_lots": bid_lots,
            "ask_lots": ask_lots,
        }
        asks[symbol] = ask
    funding = None
    if set(quotes) == set(SYMBOLS):
        shares = {symbol: CASH // (len(SYMBOLS) * ask) for symbol, ask in asks.items()}
        spent = sum(shares[symbol] * ask for symbol, ask in asks.items())
        funding = {
            "funded_names": sum(qty > 0 for qty in shares.values()),
            "residual_cash": float(CASH - spent),
            "whole_shares": shares,
            "above_historical_ask_depth": [
                symbol
                for symbol, qty in shares.items()
                if qty > spreads[symbol]["ask_lots"] * SHARES_PER_LOT
            ],
            "above_raw_ask_size": [
                symbol for symbol, qty in shares.items() if qty > spreads[symbol]["ask_lots"]
            ],
        }
    return {"quotes": spreads, "equal_weight_budget_check": funding}


def summarize(sessions):
    result = {}
    for second in ("1", "2", "3", "4", "5"):
        snapshots = [window[second] for window in sessions.values()]
        quotes = [row for snapshot in snapshots for row in snapshot["quotes"].values()]
        spreads = sorted(quote["spread_bps"] for quote in quotes)
        funding = [
            snapshot["equal_weight_budget_check"]
            for snapshot in snapshots
            if snapshot["equal_weight_budget_check"] is not None
        ]
        cash = [entry["residual_cash"] for entry in funding]
        result[second] = {
            "eligible_quote_count": len(quotes),
            "locked_quotes": spreads.count(0),
            "median_spread_bps": median(spreads) if spreads else None,
            "p90_spread_bps": spreads[ceil(0.9 * len(spreads)) - 1] if spreads else None,
            "minimum_ask_lots": min((quote["ask_lots"] for quote in quotes), default=None),
            "minimum_bid_lots": min((quote["bid_lots"] for quote in quotes), default=None),
            "complete_quote_vectors": len(funding),
            "all_sleeves_funded": sum(entry["funded_names"] == len(SYMBOLS) for entry in funding),
            "funded_names_min": min((entry["funded_names"] for entry in funding), default=None),
            "median_residual_cash": median(cash) if cash else None,
            "min_residual_cash": min(cash, default=None),
            "max_residual_cash": max(cash, default=None),
            "sleeves_above_historical_depth": sum(
                len(entry["above_historical_ask_depth"]) for entry in funding
            ),
            "sleeves_above_raw_size": sum(len(entry["above_raw_ask_size"]) for entry in funding),
        }
    return result


def verified_quote_windows(monthly, pilot):
    monthly, pilot = (_check(root, collection=True) for root in (monthly, pilot))
    receipt = checked_path(monthly / "coverage.json")
    if sha256(receipt) != COVERAGE_HASH:
        raise ValueError("Changed monthly coverage")
    coverage = json.loads(receipt.read_bytes())
    clocks = monthly_clocks()
    if set(clocks) != set(coverage["decisions"]):
        raise ValueError("Calendar disagrees with the bound monthly coverage")
    for day, (mark, _) in clocks.items():
        source = coverage["source_hashes"][f"{day}-opening-quotes"]
        path = (
            pilot / "opening-quotes.json"
            if source["original_january_pilot"]
            else monthly / f"{day}-opening-quotes.json"
        )
        path = checked_path(path)
        if sha256(path) != source["sha256"]:
            raise ValueError(f"Changed SIP quote source: {day}")
        _, kind, request = next(
            item for item in requests_for((), mark) if item[0] == "opening-quotes"
        )
        rows = market_rows(archived_pages(path, kind, request, None), kind)
        yield day, selected_quotes(rows, mark, coverage["decisions"][day]["quote_cutoffs"])


def audit(monthly, pilot):
    result = {
        day: {second: describe_snapshot(quotes) for second, quotes in windows.items()}
        for day, windows in verified_quote_windows(monthly, pilot)
    }
    return {
        "feed": "sip",
        "historical_receipt_times": "unknown",
        "settled_budget_usd": CASH,
        "shares_per_historical_round_lot": SHARES_PER_LOT,
        "coverage_sha256": COVERAGE_HASH,
        "summary": summarize(result),
        "sessions": result,
    }


def main():
    report = audit(MONTHLY, PILOT)
    output = checked_path(_check(ARCHIVE, collection=True) / "summary.json")
    publish(output, report)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
