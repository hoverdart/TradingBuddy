import importlib
from datetime import date, datetime
from pathlib import Path

import pytest


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_wholesale_vintages")


def test_wholesale_calendar_preserves_suspended_advance_and_live_full(audit):
    body = b"""
    <table>
      <tr><td>Advance Economic Indicators Report (International Trade, Retail, &amp; Wholesale)</td>
        <td>Suspended</td><td>8:30 AM</td><td>January 2026</td>
        <td>A202602270830</td><td>A202601</td></tr>
      <tr><td>Monthly Wholesale Trade: Sales and Inventories</td>
        <td>March 19, 2026</td><td>10:00 AM</td><td>January 2026</td>
        <td>A202603191000</td><td>A202601</td></tr>
    </table>
    """
    month = date(2026, 1, 1)
    editions = audit.calendar_editions(body)
    assert editions["advance"][month] is None
    assert editions["full"][month].isoformat() == "2026-03-19T10:00:00-04:00"
    with pytest.raises(ValueError, match="identifier disagrees"):
        audit.calendar_editions(body.replace(b"A202603191000", b"A202603191100"))


def test_wholesale_adjusted_rows_keep_level_growth_and_sales_separate(audit):
    month = date(2026, 3, 1)
    advance = [
        "Inventories estimates are shown in millions of dollars.",
        "Monthly Percent change",
        "March February March March 2026/ February 2026/ March 2026/",
        "2026 2026 2025 February 2026 January 2026 March 2025",
        "(a) (r) (r)",
        "Adjusted1",
        "Merchant wholesale2 trade, total 932,768 920,301 906,429 1.4 0.9 2.9",
        "Not Adjusted",
        "Merchant wholesale2 trade, total 950,000 900,000 800,000 2.5 1.1 3.0",
    ]
    full = [
        "Total sales and inventories estimates are shown in millions of dollars.",
        "Mar. Feb. Mar. Mar./ Feb./ Mar. 26/ Mar. Feb. Mar. Mar./ Feb./ Mar. 26/",
        "2026 2026 2025 Feb. Jan. Mar. 25 2026 2026 2025 Feb. Jan. Mar. 25",
        "(p) (r) (r) (p) (r) (r)",
        "Adjusted2",
        "42 U.S. Total 772,181 751,140 696,295 2.8 2.6 10.9 "
        "932,843 920,443 906,371 1.3 0.9 2.9 1.21 1.301.23",
        "Not Adjusted Sales to date",
        "42 U.S. Total 770,000 750,000 600,000 1.1 2.2 3.3 950,000 900,000 800,000 2.5 1.1 3.0",
    ]
    first = audit.adjusted_values(advance, month, "advance")
    latest = audit.adjusted_values(full, month, "full")
    assert latest["inventory_current_millions"] - first["inventory_current_millions"] == 75
    assert first["inventory_month_change_percent"] == "1.4"
    assert latest["inventory_month_change_percent"] == "1.3"
    assert latest["sales_month_change_percent"] == "2.8"
    full[1] = full[1].replace("Mar. Feb. Mar.", "Feb. Mar. Mar.")
    with pytest.raises(ValueError, match="month columns"):
        audit.adjusted_values(full, month, "full")


def test_wholesale_current_page_corroborates_month_date_and_pdf_values(audit):
    month = date(2026, 9, 1)
    scheduled = datetime(2026, 11, 9, 10, tzinfo=audit.EASTERN)
    page = b"""
    <h4>FOR IMMEDIATE RELEASE: Monday, November 9, 2026</h4>
    <h2>Monthly Wholesale Trade Report: September 2026</h2>
    <p>September 2026 sales of merchant wholesalers, seasonally adjusted, were $840.1 billion.</p>
    <p>Total inventories of merchant wholesalers, seasonally adjusted, were $1,013.1 billion.</p>
    <a href="/wholesale/pdf/mwts/currentwhl.pdf">Report</a>
    """
    values = {"sales_current_millions": 840123, "inventory_current_millions": 1013103}
    audit.corroborate_full(page, month, scheduled, values)
    with pytest.raises(ValueError, match="expected PDF edition"):
        audit.corroborate_full(page.replace(b"September", b"August"), month, scheduled, values)
    with pytest.raises(ValueError, match="inventory headline disagrees"):
        audit.corroborate_full(
            page, month, scheduled, {**values, "inventory_current_millions": 1013222}
        )
