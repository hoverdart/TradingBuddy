"""Measure fractional sizing precision on archived sector quotes and observe asset flags."""

import argparse
import base64
import hashlib
import json
import os
from datetime import UTC, datetime
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from uuid import uuid4

import requests
from audit_sector_exposure_matching import ARCHIVE as WHOLE
from audit_sector_spread_funding import CASH, MONTHLY, PILOT, SHARES_PER_LOT, verified_quote_windows
from check_sector_data_pilot import SYMBOLS
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.snapshots import sha256, write_json
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-fractional-funding-v1")
WHOLE_HASH = "0908a3f00aad9a3d0eecbc24aa475a2c28abb0adb0aac83a31c488c0c4231731"
BUY_MINIMUM = 100
UNITS_PER_SHARE = 1_000_000_000
ASSETS = "https://paper-api.alpaca.markets/v2/assets"


def quote_terms(quotes):
    terms = {}
    for symbol, row in quotes.items():
        ask, lots = Fraction(str(row["ap"])), row["as"]
        if ask <= 0 or type(lots) is not int or lots <= 0:
            raise ValueError(f"Invalid historical ask or lot count for {symbol}")
        terms[symbol] = ask, lots * SHARES_PER_LOT
    return terms


def fractional_sizing(terms, budget):
    """Apply two sizing grids at the same snapshot without modeling a fill."""
    if not terms or budget < 0:
        raise ValueError("Fractional sizing requires names and a nonnegative budget")
    equal_cents, remainder = divmod(budget * 100 // 1, len(terms))
    sleeves = {}
    quantity_cost = Fraction(0)
    for index, (symbol, (ask, size)) in enumerate(sorted(terms.items())):
        cents = equal_cents + (index < remainder)
        notional = Fraction(cents, 100)
        quantity = notional * UNITS_PER_SHARE // ask
        cost = quantity * ask / UNITS_PER_SHARE
        quantity_cost += cost
        sleeves[symbol] = {
            "notional_cents": cents,
            "quantity_units": quantity,
            "notional_at_or_above_buy_minimum": cents >= BUY_MINIMUM,
            "quantity_cost_at_or_above_buy_minimum": cost >= Fraction(BUY_MINIMUM, 100),
            "notional_within_displayed_depth": notional <= ask * size,
            "quantity_within_displayed_depth": quantity <= size * UNITS_PER_SHARE,
        }
    return {
        "sleeves": sleeves,
        "notional_cash_gap_usd": float(
            budget - Fraction(equal_cents * len(terms) + remainder, 100)
        ),
        "quantity_cash_gap_usd": float(budget - quantity_cost),
        "largest_notional_sleeve_error_usd": float(
            max(
                abs(Fraction(row["notional_cents"], 100) - budget / len(terms))
                for row in sleeves.values()
            )
        ),
    }


def check_snapshot(quotes, whole):
    terms = quote_terms(quotes)
    reference = {tuple(row["symbols"]): row for row in whole["comparisons"]}
    all_names = tuple(combinations(SYMBOLS, 3))
    if set(reference) != set(all_names) or len(whole["comparisons"]) != len(all_names):
        raise ValueError("Previous whole-share snapshot does not cover all three-fund baskets")
    return {
        "eleven_fund_full_budget": fractional_sizing(terms, Fraction(CASH)),
        "three_fund_full_budget": [
            fractional_sizing({symbol: terms[symbol] for symbol in names}, Fraction(CASH))
            for names in all_names
        ],
        "eleven_fund_matched_to_whole_shares": [
            {
                "whole_share_symbols": names,
                **fractional_sizing(
                    terms,
                    Fraction(reference[names]["invested_target_units"], whole["units_per_dollar"]),
                ),
            }
            for names in all_names
            if reference[names]["status"] == "matched"
        ],
    }


def summarize(rows):
    return {
        "allocations": len(rows),
        "all_sleeves_pass": {
            check: sum(all(sleeve[check] for sleeve in row["sleeves"].values()) for row in rows)
            for check in (
                "notional_at_or_above_buy_minimum",
                "quantity_cost_at_or_above_buy_minimum",
                "notional_within_displayed_depth",
                "quantity_within_displayed_depth",
            )
        },
        "min_sleeve_usd": min(
            sleeve["notional_cents"] for row in rows for sleeve in row["sleeves"].values()
        )
        / 100,
        "max_notional_cash_gap_usd": max(row["notional_cash_gap_usd"] for row in rows),
        "max_quantity_cash_gap_usd": max(row["quantity_cash_gap_usd"] for row in rows),
        "max_notional_sleeve_error_usd": max(
            row["largest_notional_sleeve_error_usd"] for row in rows
        ),
    }


def audit(monthly, pilot, whole_path):
    whole_path = checked_path(_check(whole_path, collection=True))
    if sha256(whole_path) != WHOLE_HASH:
        raise ValueError("Changed whole-share comparison archive")
    previous = json.loads(whole_path.read_bytes())["snapshots"]
    sessions = {}
    for day, windows in verified_quote_windows(monthly, pilot):
        matches = {
            second: quotes for second, quotes in windows.items() if set(quotes) == set(SYMBOLS)
        }
        if set(matches) != set(previous[day]):
            raise ValueError("Whole-share and fractional cohorts disagree")
        sessions[day] = {
            second: check_snapshot(quotes, previous[day][second])
            for second, quotes in matches.items()
        }
    snapshots = [row for day in sessions.values() for row in day.values()]
    summary = {
        "eleven_fund_full_budget": summarize([row["eleven_fund_full_budget"] for row in snapshots])
    }
    for field in ("three_fund_full_budget", "eleven_fund_matched_to_whole_shares"):
        summary[field] = summarize([allocation for row in snapshots for allocation in row[field]])
    return {
        "scope": "historical_ask_sizing_arithmetic",
        "original_receipt_times": "unknown",
        "whole_share_comparison_sha256": WHOLE_HASH,
        "summary": summary,
        "sessions": sessions,
    }


def asset_fields(symbol, payload):
    if not isinstance(payload, dict) or payload.get("symbol") != symbol:
        raise ValueError("Wrong asset in broker response")
    if any(type(payload.get(field)) is not bool for field in ("tradable", "fractionable")) or any(
        not isinstance(payload.get(field), str) for field in ("class", "status")
    ):
        raise ValueError("Missing or invalid broker asset flags")
    return {
        "us_equity": payload.get("class") == "us_equity",
        "active": payload.get("status") == "active",
        "tradable": payload.get("tradable") is True,
        "fractionable": payload.get("fractionable") is True,
    }


def observe_assets(destination):
    if os.environ.get("ALPACA_PAPER", "").lower() != "true":
        raise ValueError("Explicit paper mode is required for the metadata observation")
    credentials = Credentials.from_environment()
    headers = {"APCA-API-KEY-ID": credentials.key, "APCA-API-SECRET-KEY": credentials.secret}
    observations, results = {}, {}
    with requests.Session() as client:
        for symbol in SYMBOLS:
            url = f"{ASSETS}/{symbol}"
            try:
                response = client.get(url, headers=headers, timeout=(5, 10), allow_redirects=False)
                body, status = response.content, response.status_code
                received, transport_error = datetime.now(UTC).isoformat(), None
            except requests.RequestException as error:
                body, status = b"", None
                received, transport_error = datetime.now(UTC).isoformat(), type(error).__name__
            observations[symbol] = {
                "url": url,
                "observed_at_utc": received,
                "status_code": status,
                "transport_error": transport_error,
                "sha256": hashlib.sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode("ascii"),
            }
            try:
                results[symbol] = asset_fields(symbol, json.loads(body)) if status == 200 else None
            except (TypeError, ValueError):
                results[symbol] = None
    result = {
        "fractionable_active_tradable_us_equities": sum(
            bool(fields) and all(fields.values()) for fields in results.values()
        ),
        "funds": results,
    }
    write_json(destination, {"result": result, "observations": observations})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("audit", "assets"), nargs="?", default="audit")
    args = parser.parse_args()
    try:
        root = _check(ARCHIVE, collection=True)
        if args.mode == "assets":
            folder = checked_path(root / "assets")
            folder.mkdir(parents=True, exist_ok=True)
            receipt = checked_path(folder / f"{uuid4().hex}.json")
            result = observe_assets(receipt)
            print(json.dumps({**result, "archive": str(receipt)}, indent=2))
            return int(any(fields is None for fields in result["funds"].values()))
        report = audit(MONTHLY, PILOT, WHOLE / "comparison.json")
        publish(checked_path(root / "comparison.json"), report)
        print(json.dumps(report["summary"], indent=2))
        return 0
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
