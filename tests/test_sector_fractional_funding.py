import sys
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_fractional_funding as fractional  # noqa: E402


def test_fractional_sleeves_assign_remainder_cents_without_exceeding_budget():
    terms = {"XLY": (Fraction("110.05"), 100), "XLB": (Fraction("80.001"), 100)}
    allocation = fractional.fractional_sizing(terms, Fraction("10.015"))
    assert {name: row["notional_cents"] for name, row in allocation["sleeves"].items()} == {
        "XLB": 501,
        "XLY": 500,
    }
    assert allocation["notional_cash_gap_usd"] == 0.005
    assert allocation["largest_notional_sleeve_error_usd"] == 0.0075
    for symbol, row in allocation["sleeves"].items():
        ask, _ = terms[symbol]
        share_units = row["quantity_units"]
        cap = Fraction(row["notional_cents"], 100) * fractional.UNITS_PER_SHARE
        assert share_units * ask <= cap < (share_units + 1) * ask
    assert 0.005 < allocation["quantity_cash_gap_usd"] < 0.005001


def test_quantity_rounding_and_depth_are_checked_independently_of_notional():
    row = fractional.fractional_sizing({"XLB": (Fraction(3), 1)}, Fraction(1))["sleeves"]["XLB"]
    assert row["quantity_units"] == 333_333_333
    assert row["notional_at_or_above_buy_minimum"]
    assert not row["quantity_cost_at_or_above_buy_minimum"]
    constrained = fractional.fractional_sizing({"XLB": (Fraction(3), 1)}, Fraction("3.01"))
    for key in ("quantity_within_displayed_depth", "notional_within_displayed_depth"):
        assert not constrained["sleeves"]["XLB"][key]


def test_asset_flags_require_broker_identity_and_explicit_typed_metadata():
    payload = {
        "symbol": "XLB",
        "class": "us_equity",
        "status": "active",
        "tradable": True,
        "fractionable": False,
    }
    assert fractional.asset_fields("XLB", payload) == {
        "active": True,
        "us_equity": True,
        "tradable": True,
        "fractionable": False,
    }
    with pytest.raises(ValueError, match="Wrong asset"):
        fractional.asset_fields("XLK", payload)
    with pytest.raises(ValueError, match="invalid broker asset flags"):
        fractional.asset_fields("XLB", {**payload, "fractionable": "true"})


def test_historical_lot_conversion_rejects_nonpositive_or_noninteger_sizes():
    assert fractional.quote_terms({"XLB": {"ap": 1.23, "as": 2}}) == {
        "XLB": (Fraction("1.23"), 200)
    }
    for fields in ({"ap": 0, "as": 2}, {"ap": 1, "as": 0}, {"ap": 1, "as": 2.5}):
        with pytest.raises(ValueError, match="Invalid historical ask or lot count"):
            fractional.quote_terms({"XLB": fields})
