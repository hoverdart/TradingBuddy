import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_funding_vintages as funding  # noqa: E402


def test_latest_vintage_rates_do_not_fall_back_to_a_common_older_date():
    monday = date(2026, 4, 6)
    friday = date(2026, 4, 3)
    thursday = date(2026, 4, 2)
    sunday = monday - timedelta(days=1)
    sofr = Decimal("4.01")
    effr = Decimal("4.00")
    histories = {
        "SOFR": {thursday: (sofr, "")},
        "EFFR": {thursday: (effr, ""), friday: (effr, "")},
    }
    vintages = {
        "SOFR": {sunday: {}, monday: {thursday: sofr, monday: sofr}},
        "EFFR": {sunday: {thursday: effr}, monday: {thursday: effr, friday: effr}},
    }
    result = funding.opening_check(
        monday, histories, {name: sorted(rows) for name, rows in histories.items()}, vintages
    )
    opening = result["opening_calendar_date"]
    assert opening["latest_effective_dates"] == {"SOFR": str(thursday), "EFFR": str(friday)}
    assert opening["same_as_vintage_effective_dates_excluded"] == ["SOFR"]
    assert not opening["latest_effective_dates_match"]
    assert not opening["latest_pair_matches_ny_fed_export_dates"]
    assert not result["latest_ny_fed_export_dates_match"]


def test_older_equal_rates_and_later_value_revisions_are_kept_separate():
    opening = date(2026, 4, 8)
    prior = date(2026, 4, 7)
    older = date(2026, 4, 6)
    rate = Decimal("4.00")
    revision = Decimal("4.03")
    histories = {
        "SOFR": {older: (rate, ""), prior: (revision, "R")},
        "EFFR": {older: (rate, ""), prior: (rate, "")},
    }
    observations = {prior: {older: rate}, opening: {older: rate, prior: rate}}
    result = funding.opening_check(
        opening,
        histories,
        {name: sorted(rows) for name, rows in histories.items()},
        {name: observations for name in histories},
    )
    assert result["prior_calendar_date"]["latest_effective_dates_match"]
    assert not result["prior_calendar_date"]["latest_pair_matches_ny_fed_export_dates"]
    assert result["opening_calendar_date"]["latest_pair_matches_ny_fed_export_dates"]
    assert result["opening_calendar_date"][
        "different_values_from_ny_fed_export_at_latest_date"
    ] == ["SOFR"]
    summary = funding.summarize({str(opening): result})
    assert summary["expected_pair_in_prior_date_vintage"] == 0
    assert summary["expected_pair_only_in_opening_date_vintage"] == 1
