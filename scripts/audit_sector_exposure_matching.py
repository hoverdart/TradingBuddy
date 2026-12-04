"""Measure investable-dollar matching at archived sector quote snapshots."""

import json
from bisect import bisect_right
from collections import defaultdict
from fractions import Fraction
from itertools import combinations
from math import ceil, lcm
from pathlib import Path
from statistics import median

from audit_sector_spread_funding import (
    CASH,
    COVERAGE_HASH,
    MONTHLY,
    PILOT,
    SHARES_PER_LOT,
    verified_quote_windows,
)
from check_sector_data_pilot import SYMBOLS
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-exposure-matching-v1")


def rounding_grid(asks):
    groups = defaultdict(list)
    for count in range(len(asks) + 1):
        for selected in combinations(range(len(asks)), count):
            groups[sum(asks[index] for index in selected)].append(selected)
    return sorted(groups), groups


def matched_lots(asks, depth, target, grid, *, fund_all=False):
    count = len(asks)
    floors = tuple(target // (count * ask) for ask in asks)
    if any(qty > size for qty, size in zip(floors, depth, strict=True)):
        return None
    remainders = tuple(target - count * ask * qty for ask, qty in zip(asks, floors, strict=True))
    allowed = {i for i, qty in enumerate(floors) if remainders[i] and qty < depth[i]}
    required = {i for i, qty in enumerate(floors) if fund_all and qty == 0}
    if not allowed.issuperset(required):
        return None
    invested = sum(qty * ask for qty, ask in zip(floors, asks, strict=True))
    costs, groups = grid
    for cost in reversed(costs[: bisect_right(costs, target - invested)]):
        feasible = [
            subset
            for subset in groups[cost]
            if allowed.issuperset(subset) and required.issubset(subset)
        ]
        if feasible:
            # All subsets in this group spend the same amount. Larger floor
            # remainders minimize the total absolute error after rounding up.
            selected = min(feasible, key=lambda row: (-sum(remainders[i] for i in row), row))
            shares = tuple(qty + (i in selected) for i, qty in enumerate(floors))
            error = max(
                abs(count * share * ask - target) for share, ask in zip(shares, asks, strict=True)
            )
            return {
                "rounded_down_gap_units": target - invested,
                "matched_gap_units": target - invested - cost,
                "matched_shares": shares,
                "largest_sleeve_error_times_fund_count_units": error,
                "fractional_depth_supported": all(
                    target <= count * ask * size for ask, size in zip(asks, depth, strict=True)
                ),
            }
    return None


def compare_snapshot(quotes):
    asks = tuple(Fraction(str(quotes[symbol]["ap"])) for symbol in SYMBOLS)
    raw_depth = tuple(quotes[symbol]["as"] for symbol in SYMBOLS)
    if any(ask <= 0 for ask in asks) or any(
        type(size) is not int or size <= 0 for size in raw_depth
    ):
        raise ValueError("Invalid ask prices or depth in a complete sector vector")
    scale = lcm(*(ask.denominator for ask in asks))
    ask_units = tuple(int(ask * scale) for ask in asks)
    depth = tuple(size * SHARES_PER_LOT for size in raw_depth)
    grid = rounding_grid(ask_units)
    candidates = []
    for names in combinations(range(len(asks)), 3):
        basket = {"symbols": tuple(SYMBOLS[i] for i in names)}
        shares = tuple(CASH * scale // (3 * ask_units[i]) for i in names)
        target = sum(ask_units[i] * qty for i, qty in zip(names, shares, strict=True))
        basket["invested_target_units"] = target
        if any(qty > depth[i] for i, qty in zip(names, shares, strict=True)):
            basket["status"] = "three_fund_depth_unavailable"
        else:
            check = matched_lots(ask_units, depth, target, grid)
            if check is None:
                basket["status"] = "control_depth_unavailable"
            else:
                basket.update(check, status="matched")
                complete = (
                    check
                    if all(check["matched_shares"])
                    else matched_lots(ask_units, depth, target, grid, fund_all=True)
                )
                basket["all_sleeves"] = complete
        candidates.append(basket)
    return {"units_per_dollar": scale, "comparisons": candidates}


def summarize(snapshots):
    completed = []
    total = 0
    for window in snapshots.values():
        for snapshot in window.values():
            scale = snapshot["units_per_dollar"]
            for row in snapshot["comparisons"]:
                total += 1
                if row["status"] == "matched":
                    completed.append((scale, row))
    if not completed:
        raise ValueError("No complete sector exposure comparisons")
    floored = [Fraction(row["rounded_down_gap_units"], scale) for scale, row in completed]
    matched = sorted(Fraction(row["matched_gap_units"], scale) for scale, row in completed)
    deviations = [
        Fraction(row["largest_sleeve_error_times_fund_count_units"], scale * len(SYMBOLS))
        for scale, row in completed
    ]
    all_sleeves = sorted(
        Fraction(row["all_sleeves"]["matched_gap_units"], scale)
        for scale, row in completed
        if row["all_sleeves"] is not None
    )
    return {
        "snapshots": sum(len(window) for window in snapshots.values()),
        "comparisons": total,
        "complete_comparisons": len(completed),
        "exact_whole_share_matches": matched.count(0),
        "median_rounded_down_gap_usd": float(median(floored)),
        "median_matched_gap_usd": float(median(matched)),
        "p90_matched_gap_usd": float(matched[ceil(0.9 * len(matched)) - 1]),
        "maximum_matched_gap_usd": float(matched[-1]),
        "median_largest_sleeve_error_usd": float(median(deviations)),
        "maximum_sleeve_error_usd": float(max(deviations)),
        "matched_vectors_funding_every_sleeve": sum(
            all(row["matched_shares"]) for _, row in completed
        ),
        "fractional_reference_depth_supported": sum(
            row["fractional_depth_supported"] for _, row in completed
        ),
        "all_sleeves_constraint_feasible": len(all_sleeves),
        "all_sleeves_exact_matches": all_sleeves.count(0),
        "all_sleeves_median_gap_usd": float(median(all_sleeves)) if all_sleeves else None,
        "all_sleeves_p90_gap_usd": (
            float(all_sleeves[ceil(0.9 * len(all_sleeves)) - 1]) if all_sleeves else None
        ),
    }


def audit(monthly, pilot):
    snapshots = {
        day: {
            second: compare_snapshot(quotes)
            for second, quotes in windows.items()
            if set(quotes) == set(SYMBOLS)
        }
        for day, windows in verified_quote_windows(monthly, pilot)
    }
    return {
        "scope": "historical_ask_arithmetic",
        "cash_usd": CASH,
        "coverage_sha256": COVERAGE_HASH,
        "symbols": SYMBOLS,
        "summary": summarize(snapshots),
        "snapshots": snapshots,
    }


def main():
    report = audit(MONTHLY, PILOT)
    output = checked_path(_check(ARCHIVE, collection=True) / "comparison.json")
    publish(output, report)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
