import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_opening_vwap_definition import compare_opening, minute_totals  # noqa: E402


def trade(when, trade_id, size, price, *conditions, venue="P"):
    return when, {
        "t": when.isoformat(),
        "i": trade_id,
        "x": venue,
        "s": size,
        "p": Decimal(price),
        "z": "B",
        "c": list(conditions),
    }


def test_strictest_trade_condition_preserves_volume_without_adding_to_vwap():
    opened = pd.Timestamp("2026-12-01T14:30:00Z")
    _, opening = trade(opened, 1, 100, "20", " ", "O")
    _, headline = trade(opened, 2, 100, "20", " ", "Q")
    _, odd_lot = trade(opened, 3, 2, "18", " ", "F", "I")
    assert minute_totals([opening, headline, odd_lot]) == (102, 2, 100, Decimal(2000))
    with pytest.raises(ValueError, match="Unsupported Tape B"):
        minute_totals([{**opening, "z": "C"}])


def test_two_minute_exact_vwap_keeps_its_denominator_and_auction_identity():
    opened = pd.Timestamp("2026-12-01T14:30:00Z")
    later = opened + pd.Timedelta(minutes=1)
    bars = [
        (opened, {"o": Decimal(19), "vw": Decimal(20), "v": 102, "n": 2}),
        (later, {"o": Decimal(22), "vw": Decimal(22), "v": 100, "n": 1}),
    ]
    opening = trade(opened, 1, 100, "20", " ", "O")
    official = trade(opened, 2, 100, "20", " ", "Q")
    trades = [
        opening,
        official,
        trade(opened, 3, 2, "19", " ", "I", venue="T"),
        trade(later, 4, 100, "22", " "),
    ]
    auctions = [{"d": "2026-12-01", "o": [{**opening[1], "c": "O"}, {**official[1], "c": "Q"}]}]
    result = compare_opening(bars, trades, auctions, opened)
    assert [row["vwap_eligible_shares"] for row in result["minutes"]] == [100, 100]
    assert all(row["volume_matches"] and row["count_matches"] for row in result["minutes"])
    assert all(row["vwap_matches_at_six_decimals"] for row in result["minutes"])
    assert result["opening_trade_matches_auction"]
    assert result["official_open_matches_auction"]
    assert result["minute_bar_open_matches_auction_trade_price"] is False
    assert result["opening_trade_fraction_of_first_vwap_volume"] == 1
    assert result["reported_volume_weighted_minus_trade_eligible_vwap_dollars"] == (
        Decimal(4240) / 202 - 21
    )
    with pytest.raises(ValueError, match="duplicate trade identifier"):
        compare_opening(bars, [*trades, opening], auctions, opened)
