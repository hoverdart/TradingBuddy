"""Measure whole-share funding and displayed depth on the archived SPY opening grid."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from hashlib import sha256

import pandas as pd
from audit_sector_monthly_coverage import monthly_clocks
from audit_sector_spread_funding import SHARES_PER_LOT
from audit_spy_volatility_inputs import ARCHIVE, SYMBOL, execution_requests
from check_sector_data_pilot import decode_archived_pages, market_rows, quote_status
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

COVERAGE_HASH = "47ef87c977f11f51b91671e90b284d341dcf2bb46062674c1102209c6692956e"
BUDGETS = (1000, 100_000)


def whole_share_capacity(ask, displayed_shares, budget):
    whole_shares = int(budget // ask)
    funded_shares = min(whole_shares, displayed_shares)
    share_weight = ask * 100 / budget
    return {
        "one_share_step_percentage_points": str(round(share_weight, 6)),
        "target_rounding_gap_supremum_percentage_points": str(
            round(min(share_weight, Decimal(100)), 6)
        ),
        "whole_shares_at_full_budget": whole_shares,
        "cash_left_at_full_budget_usd": str(budget - whole_shares * ask),
        "shown_ask_covers_whole_share_budget": displayed_shares >= whole_shares,
        "initial_exposure_at_shown_ask_percent": str(round(funded_shares * share_weight, 6)),
    }


def quote_input(root, coverage, day, mark):
    name = f"{day}-quotes"
    path = checked_path(root / f"{name}.json")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != coverage["source_hashes"][name]:
        raise ValueError(f"SPY quote archive changed for {day}")
    declared = coverage["decisions"][day]
    if declared["opening_mark_utc"] != mark.isoformat():
        raise ValueError(f"SPY opening mark changed for {day}")
    params = dict(execution_requests(mark))["quotes"]
    pages = decode_archived_pages(json.loads(raw), path.name, "quotes", params, parse_float=Decimal)
    rows = market_rows(pages, "quotes", symbols=(SYMBOL,))[SYMBOL]
    status = quote_status(rows, mark)
    if status != declared["first_quote_in_five_seconds"] or status["status"] != "present":
        raise ValueError(f"Unverified first SPY quote for {day}")
    event = pd.Timestamp(status["first_event_at_utc"])
    row = next(row for stamp, row in rows if stamp == event)
    lots = row["as"]
    if type(lots) is not int or lots < 1:
        raise ValueError(f"Invalid SPY ask lot count on {day}")
    return event, Decimal(row["ap"]), lots * SHARES_PER_LOT


def audit(root):
    root = _check(root, collection=True)
    if "quarantine" not in root.parts:
        raise ValueError("SPY sizing evidence belongs in quarantine")
    manifest = checked_path(root / "coverage.json").read_bytes()
    if sha256(manifest).hexdigest() != COVERAGE_HASH:
        raise ValueError("SPY input coverage receipt changed")
    coverage = json.loads(manifest)
    clocks = monthly_clocks()
    if coverage["decisions"].keys() != clocks.keys():
        raise ValueError("SPY input coverage no longer matches the calendar")
    decisions = {}
    for day, (mark, _) in clocks.items():
        event, ask, displayed_shares = quote_input(root, coverage, day, mark)
        decisions[day] = {
            "quote_event_at_utc": event.isoformat(),
            "ask_usd": str(ask),
            "displayed_ask_shares": displayed_shares,
            "cash_budgets_usd": {
                str(budget): whole_share_capacity(ask, displayed_shares, budget)
                for budget in BUDGETS
            },
        }
    return {
        "scope": "initial_whole_share_sizing_from_settled_cash_before_costs",
        "symbol": SYMBOL,
        "feed": "sip",
        "input_coverage_sha256": COVERAGE_HASH,
        "historical_quote_sizes_in_round_lots": True,
        "quote_receipt_times": "unknown",
        "decisions": decisions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        report = audit(ARCHIVE)
        publish(checked_path(_check(ARCHIVE, collection=True) / "whole-share-sizing.json"), report)
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
