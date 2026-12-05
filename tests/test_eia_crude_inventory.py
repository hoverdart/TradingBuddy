import importlib
from datetime import UTC, date, datetime
from pathlib import Path

import pytest


@pytest.fixture
def eia(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_eia_crude_inventory")


def test_release_schedule_uses_the_eastern_clock_and_holiday_override(eia):
    schedule = b"""<p>10:30 a.m. eastern time on Wednesday</p>
    <table><tr><th>January 16, 2026</th><td>January 22, 2026</td>
    <td>Thursday</td><td>12:00 p.m.</td><td>Holiday</td></tr></table>"""
    releases = eia.scheduled_releases(schedule)
    week, holiday = releases[date(2026, 1, 22)]
    assert week == date(2026, 1, 16)
    assert date(2026, 1, 21) not in releases
    assert holiday.astimezone(UTC).hour == 17
    assert releases[date(2026, 3, 4)][1].astimezone(UTC).hour == 15
    assert releases[date(2026, 3, 11)][1].astimezone(UTC).hour == 14


def test_inventory_uses_the_published_difference_and_the_later_local_receipt(eia, monkeypatch):
    url = eia.INDEX + "2026/2026_02_04/wpsr_2026_02_04.php"
    heading = (
        b"<p>Data for week ending January 30, 2026&nbsp;\r\n | Release Date: February 4, 2026</p>"
        b'<a href="csv/table4.csv">Table 4</a>'
    )
    table = (
        b"STUB_1,1/30/26,1/23/26,Difference\n"
        b"Crude Oil,835.512,838.753,-3.241\n"
        b"Commercial (Excluding SPR),420.300,423.754,-3.455\n"
    )
    receipts = {
        url: (heading, {"received_at_utc": "2026-02-04T15:30:00.000000+00:00"}),
        eia.urljoin(url, "csv/table4.csv"): (
            table,
            {
                "received_at_utc": "2026-02-04T15:30:00.000001+00:00",
                "last_modified_header": "Tue, 03 Feb 2026 21:09:25 GMT",
            },
        ),
    }
    monkeypatch.setattr(eia, "read_source", lambda folder, name, url, fetch: receipts[url])
    scheduled = datetime(2026, 2, 4, 10, 30, tzinfo=eia.EASTERN)
    row = eia.release_inventory(None, scheduled, date(2026, 1, 30), url, fetch=False)
    assert row["published_change_million_barrels"] == "-3.455"
    assert row["differs_from_subtracting_displayed_levels"] is True
    assert row["archived_copies_received_by_schedule"] is False
    assert row["publisher_actual_publication_at_utc"] is None
    with pytest.raises(ValueError, match="different period"):
        eia.inventory_values(table, date(2026, 1, 23))
