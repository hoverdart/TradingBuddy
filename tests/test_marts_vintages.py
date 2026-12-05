import importlib
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def marts(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_marts_vintages")


def test_marts_keeps_distinct_monthly_columns_and_checks_release_clock(marts, monkeypatch):
    month = date(2026, 5, 1)
    calendar = b"""<table><tr><td>Advance Monthly Sales for Retail and Food Services</td>
      <td>June 17, 2026</td><td>8:30 AM</td><td>May 2026</td><td>A202606170830</td>
      <td>A202605</td></tr></table>"""
    release = marts.calendar_releases(calendar)[month]
    assert release.isoformat() == "2026-06-17T08:30:00-04:00"
    front = (
        "FOR RELEASE AT 8:30 AM EDT, WEDNESDAY, JUNE 17, 2026 "
        "ADVANCE MONTHLY SALES FOR RETAIL AND FOOD SERVICES, MAY 2026 "
        "Release Number: CB26-001 Advance estimates of U.S. retail and food services sales for "
        "May 2026, adjusted for seasonal variation and holiday and trading-day differences, "
        "but not for price changes, were $123.4 billion, down 0.2 percent (±0.4 percent)* "
        "from the previous month"
    )
    table = """Table 2. Estimated Change in Monthly Sales for Retail and Food Services
    (Estimates are shown as percents)
    May 2026 Advance Apr. 2026 Preliminary
    Apr. 2026 May 2025 Mar. 2026 Apr. 2025
    (p) (r) (r) (r)
    Retail & food services,
    total ... -0.2    4.4     0.3     5.5    6.6    7.7
    Total (excl. motor vehicle & parts) ... 0.9    3.3    −0.1    4.4   5.5   6.6
    Total (excl. motor vehicle & parts & gasoline stations) 9.9 9.9 9.9 9.9 9.9 9.9
    """
    pages = [
        SimpleNamespace(extract_text=lambda **_: front),
        SimpleNamespace(extract_text=lambda **_: table),
    ]
    monkeypatch.setattr(marts, "PdfReader", lambda _: SimpleNamespace(pages=pages))
    report = marts.parse_release(b"synthetic", month, release)
    assert report["table_2_page"] == 2
    assert report["headline_current_monthly_change_percent"] == "-0.2"
    assert report["ex_auto_current_monthly_change_percent"] == "0.9"
    assert report["ex_auto_prior_monthly_change_percent"] == "-0.1"
    with pytest.raises(ValueError, match="label differs"):
        marts.parse_release(b"synthetic", month, release + timedelta(hours=1))
    reversed_bases = table.replace("Apr. 2026 May 2025", "May 2025 Apr. 2026")
    with pytest.raises(ValueError, match="monthly-change columns"):
        marts.table_changes([line.strip() for line in reversed_bases.splitlines()], month)


def test_marts_historic_index_merges_the_icon_and_text_links(marts):
    month = date(2026, 5, 1)
    pdf = marts.ARCHIVE_URL + "adv2605.pdf"
    body = (
        f'<a title="May 2026" href="{pdf}"><img src="pdf.png"></a>'
        f'<a href="{pdf}">May 2026</a>'
        '<a title="May 2026" href="https://example.org/adv2605.pdf">May 2026</a>'
    ).encode()
    assert marts.archive_links(body) == {month: pdf}
    with pytest.raises(ValueError, match="label disagrees"):
        marts.archive_links(body.replace(b"May 2026", b"April 2026"))
