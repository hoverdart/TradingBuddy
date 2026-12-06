import importlib
from decimal import Decimal
from pathlib import Path

import pytest


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_c29_cpi_vintages")


def test_cpi_vintage_requires_first_observation_on_release_day(audit):
    vintage_days, months = audit.VINTAGES[:2], audit.MONTHS[:3]
    series = audit.SERIES["core"]
    body = (
        f"observation_date,{series}_20260212,{series}_20260213\n"
        "2025-11-01,330.000,331.043\n"
        "2025-12-01,331.000,331.814\n"
        "2026-01-01,,332.793\n"
    ).encode()
    levels = audit.alfred_levels(body, series, vintage_days, months)
    assert levels[months[2]] == {vintage_days[1]: Decimal("332.793")}
    assert audit.rounded_change(
        levels[months[1]][vintage_days[1]], levels[months[0]][vintage_days[1]]
    ) == Decimal("0.2")

    with pytest.raises(ValueError, match="requested vintage dates"):
        audit.alfred_levels(body.replace(b"20260212", b"20260213"), series, vintage_days, months)
    with pytest.raises(ValueError, match="before its release day"):
        audit.alfred_levels(
            body.replace(b",,332.793", b",332.793,332.793"), series, vintage_days, months
        )
    with pytest.raises(ValueError, match="lacks a positive"):
        audit.alfred_levels(body.replace(b",,332.793", b",,"), series, vintage_days, months)


def test_cpi_rounding_compares_published_precision(audit):
    assert audit.rounded_change(Decimal("100.050"), Decimal("100.000")) == Decimal("0.1")
    assert audit.rounded_change(Decimal("99.950"), Decimal("100.000")) == Decimal("-0.1")
    assert audit.rounded_change(Decimal("99.951"), Decimal("100.000")) == Decimal("0.0")
