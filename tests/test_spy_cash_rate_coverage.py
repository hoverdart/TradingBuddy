import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_funding_basis as funding  # noqa: E402
import audit_spy_cash_rate_coverage as cash  # noqa: E402
import audit_spy_daily_cash_inputs as daily  # noqa: E402


def test_vintage_must_match_requested_date_and_unique_prior_effective_dates():
    vintage = date(2019, 1, 2)
    start = date(2018, 12, 24)
    rows = b"2018-12-28,2.40\n2018-12-31,\n"
    assert cash.vintage_rows(
        b"observation_date,EFFR_20190102\n" + rows, vintage=vintage, start=start, end=vintage
    ) == {date(2018, 12, 28): Decimal("2.40")}
    with pytest.raises(ValueError, match="Wrong ALFRED series or vintage"):
        cash.vintage_rows(
            b"observation_date,EFFR_20190103\n" + rows, vintage=vintage, start=start, end=vintage
        )
    with pytest.raises(ValueError, match="duplicate ALFRED observation"):
        cash.vintage_rows(
            b"observation_date,EFFR_20190102\n" + rows + b"2018-12-31,2.40\n",
            vintage=vintage,
            start=start,
            end=vintage,
        )
    with pytest.raises(ValueError, match="Invalid ALFRED observation"):
        cash.vintage_rows(
            b"observation_date,EFFR_20190102\n2019-01-02,2.42\n",
            vintage=vintage,
            start=start,
            end=vintage,
        )


def test_cash_rate_coverage_keeps_date_vintages_separate_and_replays_archives(
    tmp_path, monkeypatch
):
    decision = date(2019, 1, 2)
    clocks = {decision.isoformat(): (pd.Timestamp("2019-01-02T14:32:00Z"), ())}
    calls = []

    def get(url, *, params, **kwargs):
        calls.append((url, params))
        if url == cash.NY_FED:
            assert params["startDate"] == (decision - timedelta(days=14)).isoformat()
            rows = [
                {
                    "effectiveDate": effective,
                    "type": "EFFR",
                    "percentRate": rate,
                    "revisionIndicator": flag,
                }
                for effective, rate, flag in [("2018-12-28", 2.42, "R"), ("2018-12-31", 2.4, "")]
            ]
            content = json.dumps({"refRates": rows}).encode()
        elif params["vintage_date"] == "2019-01-01":
            content = b"observation_date,EFFR_20190101\n2018-12-28,2.40\n"
        else:
            assert params["vintage_date"] == "2019-01-02"
            content = b"observation_date,EFFR_20190102\n2018-12-28,2.42\n2018-12-31,2.40\n"
        return SimpleNamespace(content=content, status_code=200)

    monkeypatch.setattr(cash, "monthly_clocks", lambda: clocks)
    monkeypatch.setattr(cash.requests, "get", get)
    report = cash.audit(tmp_path, fetch=True)
    assert cash.audit(tmp_path) == report
    assert len(calls) == len(report["source_hashes"]) == 3
    assert report["ny_fed_marked_revision_dates"] == ["2018-12-28"]
    result = report["decisions"]["2019-01-02"]
    assert result["prior_calendar_date"]["latest_effective_date"] == "2018-12-28"
    assert result["prior_calendar_date"]["latest_agrees_with_current_ny_fed"] is False
    assert result["decision_calendar_date"]["latest_effective_date"] == "2018-12-31"
    assert result["decision_calendar_date"]["latest_agrees_with_current_ny_fed"] is True
    assert result["changed_shared_effective_dates"] == ["2018-12-28"]
    assert result["additional_same_day_effective_dates"] == ["2018-12-31"]


def test_daily_batch_rejects_truncated_columns_and_preserves_empty_earlier_vintage():
    start, end = date(2018, 12, 28), date(2019, 1, 2)
    vintages = (date(2019, 1, 1), end)
    header = b"observation_date,EFFR_20190101,EFFR_20190102\n"
    data = b"2018-12-28,2.40,2.42\n2018-12-31,,2.43\n"
    coverage = daily.batch_vintages(header + data, vintages, start, end)
    assert coverage[vintages[0]] == {start: Decimal("2.40")}
    assert coverage[end] == {start: Decimal("2.42"), date(2018, 12, 31): Decimal("2.43")}

    with pytest.raises(ValueError, match="all requested EFFR vintage columns"):
        daily.batch_vintages(b"observation_date,EFFR_20190101\n", vintages, start, end)
    with pytest.raises(ValueError, match="Invalid ALFRED observation on"):
        daily.batch_vintages(header + data + b"2019-01-02,,2.45\n", vintages, start, end)


def test_funding_coverage_keeps_source_dates_and_the_method_change_separate():
    old, changed, monday, gap, following = map(
        date.fromisoformat, ("2024-11-21", "2024-11-22", "2024-11-25", "2024-11-26", "2024-11-27")
    )
    thursday, friday, opening = map(date.fromisoformat, ("2026-04-02", "2026-04-03", "2026-04-06"))
    marker = (Decimal("4.5"), "")
    history = {
        "SOFR": dict.fromkeys((old, changed, thursday, opening), marker),
        "EFFR": dict.fromkeys((old, changed, thursday, friday, opening), marker),
    }
    coverage = funding.coverage(
        [changed, monday, following, opening],
        {changed: old, monday: changed, following: gap, opening: thursday},
        history,
    )

    assert coverage["latest_historical_dates_match"] == 3
    assert coverage["matched_latest_dates_by_sofr_method"] == {"original": 1, "updated": 2}
    assert coverage["both_rates_present_for_previous_equity_session"] == 3
    assert coverage["missing_previous_equity_session_rates"] == [
        {
            "opening_date_et": "2024-11-27",
            "previous_equity_session_et": "2024-11-26",
            "rates_missing_on_previous_equity_session": ["SOFR", "EFFR"],
        }
    ]
    assert coverage["effective_date_calendar_exceptions"][-1][
        "latest_historical_effective_dates"
    ] == {
        "SOFR": "2026-04-02",
        "EFFR": "2026-04-03",
    }
