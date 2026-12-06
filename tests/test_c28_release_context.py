import importlib
from datetime import date, time
from pathlib import Path

import pytest


@pytest.fixture
def context(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_c28_release_context")


@pytest.mark.parametrize(
    ("month", "release_hour"),
    [(2, 15), (7, 14)],
)
def test_calendar_keeps_date_only_rows_and_the_half_open_first_hour(context, month, release_hour):
    day = date(2026, month, 9)
    census = context.stamp(f"{day}T{release_hour}:00:00Z")
    calendar = {
        day: [
            (time(11), "At the end"),
            (time(10), "At Census release"),
            (time(10, 59), "Inside the hour"),
            (None, "Date only"),
            (time(9, 59), "Earlier"),
        ],
    }
    assert [
        (row["scheduled_at_utc"], row["relation"])
        for row in context.event_rows(calendar, day, census)
    ] == [
        (None, "date_only"),
        (f"{day}T{release_hour - 1}:59:00+00:00", "earlier_same_day"),
        (f"{day}T{release_hour}:00:00+00:00", "at_census_clock"),
        (f"{day}T{release_hour}:59:00+00:00", "inside_first_hour_after"),
        (f"{day}T{release_hour + 1}:00:00+00:00", "at_or_after_first_hour_end"),
    ]


def test_storage_holiday_replaces_the_regular_thursday_clock(context):
    body = b"""
    <title>Weekly Natural Gas Storage Report Schedule</title>
    <p>Release time is at 10:30 a.m. eastern time on Thursdays with the following exceptions.</p>
    <table><tr>
      <td>November 13, 2026</td><td>Friday</td><td>10:30 a.m.</td><td>Veterans Day</td>
    </tr></table>
    """
    regular, shifted = date(2026, 7, 9), date(2026, 11, 12)
    calendar = context.eia_calendar(body, (regular, shifted))
    assert calendar == {
        regular: [(time(10, 30), "Weekly Natural Gas Storage Report")],
        date(2026, 11, 13): [(time(10, 30), "Weekly Natural Gas Storage Report")],
    }
