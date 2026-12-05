import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_iex_quote_size_reconciliation as sizes  # noqa: E402


def test_size_comparison_preserves_equal_time_order_multiplicity_and_ambiguity():
    times = pd.date_range("2026-12-04T16:10:00Z", periods=5, freq="s")
    first, second, third, fourth, fifth = times
    base = {"bx": "V", "bp": 100, "bs": 20, "ax": "V", "ap": 101, "as": 10}
    changed = {**base, "bs": 100}
    lot_scaled = {**base, "bs": 800, "as": 400}
    away = {**base, "ax": "P"}
    live = [
        (first, base),
        (first, changed),
        (first, base),
        (second, base),
        (third, base),
        (fourth, away),
    ]
    history = [
        (first, changed),
        (first, base),
        (second, base),
        (third, lot_scaled),
        (fourth, away),
        (fifth, base),
    ]

    result = sizes.compare_books(live, history, 40)
    assert result["shared_event_timestamps"] == 4
    assert result["history_only_event_timestamps"] == 1
    assert result["counts"] == {
        "conflicting_sets_with_different_order": 1,
        "ineligible_single_book_pairs": 1,
        "matching_prices_with_eligible_size_pairs": 2,
        "size_pairs_equal_after_stream_lot_scaling": 1,
        "size_pairs_equal_without_scaling": 1,
        "timestamps_with_different_book_sets": 1,
        "timestamps_with_different_multiplicity": 1,
        "timestamps_with_identical_conflicting_sets": 1,
        "timestamps_with_identical_distinct_book_sets": 3,
    }
