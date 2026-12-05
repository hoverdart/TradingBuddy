"""Validate price and size fields in decimal-preserving market receipts."""

from decimal import Decimal
from math import isfinite


def positive(value):
    if type(value) is Decimal:
        return value.is_finite() and value > 0
    return type(value) in (int, float) and isfinite(value) and value > 0


def usable_quote(row):
    return (
        all(positive(row.get(key)) for key in ("bp", "ap", "bs", "as")) and row["bp"] <= row["ap"]
    )
