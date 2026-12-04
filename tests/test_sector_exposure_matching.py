import sys
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_exposure_matching as matching  # noqa: E402


def test_optimized_rounding_matches_an_independent_exhaustive_oracle():
    asks = (15, 16, 17, 19, 28)
    depth = (3, 2, 4, 3, 2)
    grid = matching.rounding_grid(asks)
    for target in range(0, 201):
        floors = tuple(target // (len(asks) * ask) for ask in asks)
        actual = matching.matched_lots(asks, depth, target, grid)
        if any(qty > cap for qty, cap in zip(floors, depth, strict=True)):
            assert actual is None
            continue
        lots = (
            tuple(range(floor, min(floor + bool(target % (len(asks) * ask)), cap) + 1))
            for floor, ask, cap in zip(floors, asks, depth, strict=True)
        )
        scores = {}
        for candidate in product(*lots):
            invested = sum(ask * qty for ask, qty in zip(asks, candidate, strict=True))
            if invested > target:
                continue
            deviation = sum(
                abs(ask * qty * len(asks) - target)
                for ask, qty in zip(asks, candidate, strict=True)
            )
            ups = tuple(i for i, qty in enumerate(candidate) if qty > floors[i])
            scores[candidate] = (target - invested, deviation, ups)
        best = min(scores, key=scores.get)
        assert actual["matched_shares"] == best
        assert actual["matched_gap_units"] == scores[best][0]


def test_quote_arithmetic_uses_every_three_fund_set_and_exact_tick_units():
    quotes = {name: {"ap": 49.99, "as": 1} for name in matching.SYMBOLS}
    snapshot = matching.compare_snapshot(quotes)
    assert snapshot["units_per_dollar"] == 100
    assert len(snapshot["comparisons"]) == 165
    assert len({entry["symbols"] for entry in snapshot["comparisons"]}) == 165
    assert {entry["invested_target_units"] for entry in snapshot["comparisons"]} == {89982}
    assert {entry["matched_gap_units"] for entry in snapshot["comparisons"]} == {0}
    assert all(entry["fractional_depth_supported"] for entry in snapshot["comparisons"])
    result = matching.summarize({"2019-01-02": {"1": snapshot}})
    assert result["exact_whole_share_matches"] == 165
    assert result["median_rounded_down_gap_usd"] == 349.93
    assert result["median_matched_gap_usd"] == 0


def test_full_breadth_is_only_available_when_minimum_share_cost_fits():
    asks = (4, 5, 7)
    grid = matching.rounding_grid(asks)
    assert matching.matched_lots(asks, (2, 2, 2), 14, grid, fund_all=True) is None
    exact = matching.matched_lots(asks, (2, 2, 2), 16, grid, fund_all=True)
    assert exact["matched_shares"] == (1, 1, 1)
    assert exact["matched_gap_units"] == 0
    assert matching.matched_lots(asks, (2, 2, 0), 16, grid, fund_all=True) is None
