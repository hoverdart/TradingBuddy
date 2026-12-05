import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_h41_liquidity as audit  # noqa: E402


def test_board_parser_binds_release_date_and_uses_weekly_average_column():
    page = b"""
    <div class="dates">
      Release Date:
      December 29, 2025
    </div>
    <table>
      <thead>
        <tr>
          <td>Reserve Bank credit, related items, and reserve balances of depository<br>
            institutions</td>
          <td>Averages of daily figures</td>
        </tr>
        <tr><td id="week">Week ended Dec 24, 2025</td><td id="day">Wednesday</td></tr>
      </thead>
      <tbody>
        <tr>
          <td>U.S. Treasury, General Account</td><td header="week">200</td><td header="day">250</td>
        </tr>
        <tr>
          <td>Reserve balances with Federal Reserve Banks</td>
          <td header="week">1,000</td><td header="day">900</td>
        </tr>
      </tbody>
    </table>
    """
    release = date(2025, 12, 29)
    assert audit.board_week(page, release) == (
        date(2025, 12, 24),
        {"WRESBAL": 1000, "WTREGEN": 200},
    )
    with pytest.raises(ValueError, match="requested release date"):
        audit.board_week(page, date(2025, 12, 26))


def test_opening_uses_prior_board_release_and_excludes_same_day_alfred_vintage():
    releases = (date(2025, 12, 18), date(2025, 12, 29))
    weekly = {
        releases[0]: {
            "reference_wednesday": "2025-12-17",
            "first_matching_alfred_vintage": "2025-12-18",
        },
        releases[1]: {
            "reference_wednesday": "2025-12-24",
            "first_matching_alfred_vintage": "2025-12-30",
        },
    }
    slots = schedule("2025-12-29", "2025-12-31")
    release_day, next_day, following = (
        audit.opening_row(row, releases, weekly) for row in slots.itertuples()
    )
    assert release_day["same_day_board_release_excluded"]
    assert release_day["reference_wednesday"] == "2025-12-17"
    assert next_day["reference_wednesday"] == "2025-12-24"
    assert not next_day["both_alfred_legs_match_by_prior_date"]
    assert following["both_alfred_legs_match_by_prior_date"]


def test_alfred_normalizes_each_observation_using_the_units_for_its_vintage():
    before, after = date(2025, 11, 12), date(2025, 11, 13)
    reference = date(2025, 11, 5)
    page = b"""
    <h1>Reserve balances: Week Average (WRESBAL)</h1>
    <table>
      <tr><td>Units</td><td></td><td></td></tr>
      <tr><td>Billions of U.S. Dollars</td><td>2019-08-21</td><td>2025-11-12</td></tr>
      <tr><td>Millions of U.S. Dollars</td><td>2025-11-13</td><td>2026-05-29</td></tr>
      <tr><td>Frequency</td><td></td><td></td></tr>
    </table>
    """
    series = "WRESBAL"
    units = {series: audit.vintage_units(page, series)}
    histories = {
        series: {before: {reference: Decimal("1200.123")}, after: {reference: Decimal("1200123")}}
    }
    levels = {series: 1_200_123}
    assert audit.dated_agreement(histories, units, before, reference, levels) == {series: "matches"}
    assert audit.dated_agreement(histories, units, after, reference, levels) == {series: "matches"}
