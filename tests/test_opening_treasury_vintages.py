import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_treasury_release_calendar as h15  # noqa: E402
import audit_opening_treasury_vintages as treasury  # noqa: E402

PRIOR = date(2026, 5, 22)
BEFORE = date(2026, 5, 25)
OPENING = date(2026, 5, 26)
VINTAGES = (BEFORE, OPENING)


def test_alfred_vintage_columns_and_bounds_are_explicit():
    assert treasury.vintage_request("DGS2", VINTAGES, PRIOR, OPENING) == {
        "id": "DGS2,DGS2",
        "cosd": "2026-05-22,2026-05-22",
        "coed": "2026-05-26,2026-05-26",
        "vintage_date": "2026-05-25,2026-05-26",
    }
    body = (
        b"observation_date,DGS2_20260525,DGS2_20260526\n"
        b"2026-05-22,.,0\n2026-05-25,,.\n2026-05-26,,-0.01\n"
    )
    versions = treasury.vintage_yields(body, "DGS2", VINTAGES, PRIOR, OPENING)
    assert versions[BEFORE] == {}
    assert versions[OPENING] == {PRIOR: Decimal("0"), OPENING: Decimal("-0.01")}


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (b"observation_date,DGS2_20260525\n2026-05-22,1\n", "every requested"),
        (b"observation_date,DGS10_20260525,DGS2_20260526\n2026-05-22,1,1\n", "every requested"),
        (
            b"observation_date,DGS2_20260525,DGS2_20260526\n2026-05-26,1,1\n",
            "Invalid DGS2 observation",
        ),
        (
            b"observation_date,DGS2_20260525,DGS2_20260526\n2026-05-22,1,1\n2026-05-22,1,1\n",
            "Duplicate or malformed",
        ),
    ],
)
def test_alfred_rejects_truncation_wrong_series_future_values_and_duplicates(body, error):
    with pytest.raises(ValueError, match=error):
        treasury.vintage_yields(body, "DGS2", VINTAGES, PRIOR, OPENING)


def test_opening_date_vintage_does_not_fill_a_prior_day_gap():
    versions = {
        "2y": {
            BEFORE: {PRIOR: Decimal("1")},
            OPENING: {PRIOR: Decimal("1.02"), OPENING: Decimal("1")},
        },
        "10y": {BEFORE: {date(2026, 5, 21): Decimal("2")}, OPENING: {PRIOR: Decimal("2")}},
    }
    history = {PRIOR: {"2y": Decimal("1"), "10y": Decimal("2")}}
    check = treasury.opening_check(OPENING, PRIOR, history, versions)
    assert check["prior_vintage_maturities_present"] == ["2y"]
    assert not check["prior_vintage_pair_present"]
    assert check["opening_date_vintage_pair_present"]
    assert check["opening_date_vintage_includes_opening_session_maturities"] == ["2y"]
    assert check["changed_between_vintages"] == ["2y"]
    assert check["prior_vintage_disagrees_with_treasury"] == []
    assert check["opening_date_vintage_disagrees_with_treasury"] == ["2y"]
    assert (
        treasury.summary({str(OPENING): check})["required_pairs_only_in_opening_date_vintage"] == 1
    )


def test_h15_monthly_slots_preserve_explicit_eastern_times_and_missing_days():
    body = b"""<title>Federal Reserve Board - Calendar: May 2026</title>
    <div class="row"><div class="col-xs-2"><p>4:15 p.m.</p></div>
    <div class="col-xs-7"><p>H.15 - Selected Interest Rates</p></div>
    <div class="col-xs-3"><p>22, 26</p></div></div>"""
    month = date(2026, 5, 1)
    assert h15.release_slots(body, month) == {
        date(2026, 5, 22): datetime(2026, 5, 22, 20, 15, tzinfo=UTC),
        date(2026, 5, 26): datetime(2026, 5, 26, 20, 15, tzinfo=UTC),
    }
    with pytest.raises(ValueError, match="duplicate"):
        h15.release_slots(body.replace(b"22, 26", b"22, 22"), month)


def test_h15_schedule_cannot_backdate_an_opening_vintage_or_fill_an_exact_lag():
    second, third = date(2026, 5, 21), date(2026, 5, 20)
    source = {"2y": Decimal("1"), "10y": Decimal("2")}
    versions = {
        maturity: {BEFORE: {second: value}, OPENING: {PRIOR: value, second: value}}
        for maturity, value in source.items()
    }
    slots = {OPENING: datetime(2026, 5, 26, 20, 15, tzinfo=UTC)}
    _, row = h15.opening_row(
        datetime(2026, 5, 26, 13, 30, tzinfo=UTC),
        (PRIOR, second, third),
        slots,
        sorted(slots),
        {PRIOR: source, second: source},
        versions,
    )
    assert row["opening_date_only_alfred_pair_and_h15_slot_after_cutoff"]
    assert not row["prior_session_pair_in_prior_date_alfred_vintage"]
    assert row["exact_equity_session_lags"]["2"]["prior_vintage_matches_latest_treasury_pair"]
    assert not row["exact_equity_session_lags"]["3"]["pair_in_prior_calendar_day_vintage"]
