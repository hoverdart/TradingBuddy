"""Compare whole-share capacity around the fixed historical SPY openings."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from audit_sector_monthly_coverage import monthly_clocks
from audit_sector_spread_funding import SHARES_PER_LOT
from audit_spy_historical_cutoffs import bound_json
from audit_spy_opening_quote_boundaries import ARCHIVE as BOUNDARY_ARCHIVE
from audit_spy_whole_share_sizing import ARCHIVE as SIP_ARCHIVE
from audit_spy_whole_share_sizing import BUDGETS, COVERAGE_HASH, SYMBOL, quote_input
from audit_xlf_basket_quotes import quote_history
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

BOUNDARY_HASH = "6d2b226f8a29ae77d22938e3b9b8a82ba31c6a38444aa750c1be5bbef4244569"


def quote_capacity(event, ask, displayed_shares):
    budgets = {}
    for budget in BUDGETS:
        affordable = int(budget // ask)
        budgets[str(budget)] = {
            "whole_shares_affordable": affordable,
            "whole_shares_supported_at_displayed_ask": min(affordable, displayed_shares),
        }
    return {
        "quote_event_at_utc": event.isoformat(),
        "ask_usd": str(ask),
        "displayed_ask_shares": displayed_shares,
        "cash_budgets_usd": budgets,
    }


def session_depth(root, coverage, boundary, day, mark):
    rows, receipt = quote_history(
        checked_path(root / BOUNDARY_ARCHIVE / f"{day}-before.json"),
        (SYMBOL,),
        mark,
        "sip",
        None,
    )
    status = receipt["statuses"][SYMBOL]
    if (
        status["status"] != "two_sided"
        or status != boundary["latest_at_or_before_cutoff"]
        or receipt["receipt_sha256"] != boundary["at_or_before_archive_sha256"]
    ):
        raise ValueError(f"Unverified pre-cutoff quote for {day}")
    if coverage["source_hashes"][f"{day}-quotes"] != boundary["after_archive_sha256"]:
        raise ValueError(f"Unverified post-cutoff archive for {day}")
    after_at, after_ask, after_shares = quote_input(root / SIP_ARCHIVE, coverage, day, mark)
    before_at, before_quote = rows[SYMBOL][-1]
    before_lots = before_quote["as"]
    if type(before_lots) is not int or before_lots < 1:
        raise ValueError(f"Invalid pre-cutoff ask lot count for {day}")
    if (
        boundary["cutoff_utc"] != mark.isoformat()
        or after_at.isoformat() != boundary["first_in_window_from_cutoff"]["first_event_at_utc"]
        or not before_at < mark < after_at
    ):
        raise ValueError(f"Quotes do not straddle the archived cutoff for {day}")
    return {
        "cutoff_utc": mark.isoformat(),
        "last_event_before_cutoff": quote_capacity(
            before_at, Decimal(before_quote["ap"]), before_lots * SHARES_PER_LOT
        ),
        "first_usable_event_after_cutoff": quote_capacity(after_at, after_ask, after_shares),
    }


def audit(root):
    root = _check(root, collection=True)
    boundaries = bound_json(root, BOUNDARY_ARCHIVE / "coverage.json", BOUNDARY_HASH)["sessions"]
    coverage = bound_json(root, SIP_ARCHIVE / "coverage.json", COVERAGE_HASH)
    clocks = monthly_clocks()
    if boundaries.keys() != clocks.keys() or coverage["decisions"].keys() != clocks.keys():
        raise ValueError("Changed SPY opening cutoff grid")
    return {
        "scope": "historical_whole_share_capacity_from_settled_cash_before_costs",
        "symbol": SYMBOL,
        "feed": "sip",
        "boundary_audit_sha256": BOUNDARY_HASH,
        "input_coverage_sha256": COVERAGE_HASH,
        "shares_per_historical_round_lot": SHARES_PER_LOT,
        "original_local_quote_receipt_times": "unknown",
        "sessions": {
            day: session_depth(root, coverage, boundaries[day], day, mark)
            for day, (mark, _) in clocks.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root)
        publish(checked_path(root / BOUNDARY_ARCHIVE / "whole-share-depth.json"), report)
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
