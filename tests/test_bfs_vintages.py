import importlib
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

TABLE = """
November 12, 2026 — The U.S. Census Bureau announced the following seasonally adjusted business
application and formation statistics for October 2026.
BUSINESS APPLICATIONS
OCT 2026 /
U.S. Business Applications: OCT 2026
SEP 2026
Total 1,000 -0.5%°
High-Propensity 300 -0.7%°
With Planned Wages 50 Z°
Next release: December 11, 2026
Business Applications - At a Glance
US Northeast Midwest South West
Total OCT 2026 1,000 100 200 300 400
OCT 2026 / SEP 2026 -0.5% +0.1% +0.2% +0.3% +0.4%
High-Propensity OCT 2026 300 30 60 90 120
OCT 2026 / SEP 2026 -0.7% +0.1% +0.2% +0.3% +0.4%
With Planned Wages OCT 2026 50 5 10 15 20
OCT 2026 / SEP 2026 Z +0.1% +0.2% +0.3% +0.4%
"""
COVER = """FOR RELEASE AT 10:00 AM EST, NOVEMBER 12, 2026
BUSINESS FORMATION STATISTICS, OCTOBER 2026
Release Number: CB26-184
Notice: The latest annual update was applied during the October 2026 monthly release.
"""


@pytest.mark.parametrize("page", [1, 2])
def test_bfs_pdf_bindings_pick_the_application_page_and_keep_z_unclassified(monkeypatch, page):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    audit = importlib.import_module("audit_bfs_vintages")
    clock = datetime(2026, 11, 12, 10, tzinfo=audit.EASTERN)
    month = clock.date().replace(month=10, day=1)
    document = COVER + ("\f" if page == 2 else "") + TABLE + "\f"
    monkeypatch.setattr(
        audit.subprocess, "run", lambda *_args, **_kw: SimpleNamespace(stdout=document.encode())
    )
    report = audit.parse_pdf(b"fixture", month, clock)
    assert report["application_table_pdf_page"] == page
    assert report["annual_update_printed"] is True
    assert report["seasonally_adjusted_us"]["planned_wages"] == {
        "current_count": 50,
        "published_monthly_change_percent": None,
        "change_status": "below_reporting_threshold",
    }
    assert (
        report["seasonally_adjusted_us"]["high_propensity"]["published_monthly_change_percent"]
        == "-0.7"
    )
    with pytest.raises(ValueError, match="printed release clock"):
        audit.parse_pdf(b"fixture", month, clock.replace(hour=11))
    with pytest.raises(ValueError, match="national and compact values disagree"):
        audit.parse_table(TABLE.replace("-0.7%°", "-0.8%°"), month, clock)
