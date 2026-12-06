import importlib
from datetime import date
from pathlib import Path

import pytest


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_c28_bfs_revisions")


def test_alfred_archive_requires_the_exact_vintage_and_no_future_counts(audit, monkeypatch):
    base, jan, feb = (date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1))
    days = (date(2026, 2, 11), date(2026, 3, 11))
    monkeypatch.setattr(audit, "MONTHS", (base, jan, feb))
    monkeypatch.setattr(audit.bfs, "MONTHS", (jan, feb))
    series = audit.SERIES["high_propensity"][0]
    body = (
        f"observation_date,{series}_20260211,{series}_20260311\n"
        "2025-12-01,135,137\n"
        "2026-01-01,145,146\n"
        "2026-02-01,,152\n"
    ).encode()
    assert audit.alfred_counts(body, series, days) == {
        base: {days[0]: 135, days[1]: 137},
        jan: {days[0]: 145, days[1]: 146},
        feb: {days[1]: 152},
    }
    with pytest.raises(ValueError, match="vintage dates"):
        audit.alfred_counts(body.replace(b"20260311", b"20260312"), series, days)
    with pytest.raises(ValueError, match="before its scheduled first edition"):
        audit.alfred_counts(body.replace(b"02-01,,152", b"02-01,149,152"), series, days)
    with pytest.raises(ValueError, match="positive integer"):
        audit.alfred_counts(body.replace(b"02-01,,152", b"02-01,,"), series, days)


def test_census_change_check_keeps_the_z_boundary_strict(audit):
    suppressed = {
        "change_status": "below_reporting_threshold",
        "published_monthly_change_percent": None,
    }
    assert audit.confirms_change(suppressed, 2000, 2000)
    assert audit.confirms_change(suppressed, 2000, 2001)
    assert not audit.confirms_change(suppressed, 2001, 2000)

    printed = {"change_status": "numeric", "published_monthly_change_percent": "-4.5"}
    assert audit.confirms_change(printed, 34131, 35731)
    assert not audit.confirms_change(printed, 34131, 35786)
