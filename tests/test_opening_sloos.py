import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_sloos as sloos  # noqa: E402
import audit_opening_sloos_release_clock as clock  # noqa: E402


def test_response_count_table_requires_matching_denominator():
    def table(counts):
        rows = "".join(
            f"<tr><th>{answer}</th><td>{count}</td></tr>"
            for answer, count in zip(sloos.STANDARDS.answers, counts, strict=True)
        )
        return BeautifulSoup(
            "<h4 id='q1-1'>A. Standards for large and middle-market firms</h4>"
            "<table aria-labelledby='q1 q1-1'><tr><th></th><th>All Respondents</th></tr>"
            f"<tr><th>Banks</th><th>Percent</th></tr>{rows}</table>",
            "html.parser",
        )

    assert sloos.response_counts(table([1, 5, 52, 1, 1, 60])) == (60, 6, 2)
    with pytest.raises(ValueError, match="disagree with their total"):
        sloos.response_counts(table([1, 5, 52, 1, 1, 61]))


def test_demand_uses_question_four_and_the_large_firm_column_of_panel_three():
    answers = "".join(
        f"<tr><th>{answer}</th><td>{count}</td></tr>"
        for answer, count in zip(sloos.DEMAND.answers, (0, 7, 47, 6, 0, 60), strict=True)
    )
    question = (
        "<h5>(Status of Policy as of January 2026)</h5>"
        "<h4 id='q4-1'>A. Demand for C&amp;I loans from large and middle-market firms</h4>"
        "<table aria-labelledby='q4 q4-1'><tr><th></th><th>All Respondents</th></tr>"
        f"<tr><th>Banks</th><th>Percent</th></tr>{answers}</table>"
    )
    chart = (
        '<table title="Figure 1: Measures of Supply and Demand for C&amp;I Loans">'
        f"<tr><th>Period</th><th>Panel 1: {sloos.STANDARDS.panel_title}</th>"
        f"<th>Panel 2: Loan spreads</th><th>Panel 3: {sloos.DEMAND.panel_title}</th></tr>"
        f"<tr>{'<th>Large and medium</th><th>Small</th>' * 3}</tr>"
        "<tr><td>2026:1</td><td>5.3</td><td>8.9</td><td>7.0</td><td>0</td>"
        "<td>1.7</td><td>4.0</td></tr></table>"
    )

    def response(name, url, params):
        if url == sloos.ALFRED:
            assert params["id"] == "DRSDCILM,DRSDCILM,DRSDCILM"
            assert name == "alfred-demand-survey-2026-01-01-with-following-date"
            return (
                b"observation_date,DRSDCILM_20260201,DRSDCILM_20260202,DRSDCILM_20260203\n"
                b"1991-10-01,-33.3,,\n2026-01-01,,1.7,1.7\n",
                "c" * 64,
            )
        html = question if name.endswith("table-1") else chart
        return (html + '<p id="lastUpdate">Last Update: February 2, 2026</p>').encode(), "a" * 64

    edition = sloos.read_edition(response, "202601", sloos.DEMAND)
    assert (edition["respondents"], edition["stronger"], edition["weaker"]) == (60, 7, 6)
    assert edition["board_chart_percent"] == edition["response_count_percent_rounded"] == "1.7"
    sloos.check_vintages(response, [edition], sloos.DEMAND)
    assert edition["crosschecked_date_et"] == "2026-02-02"


def test_vintage_agreement_requires_a_new_row_on_the_board_date():
    def response(_, url, params):
        assert url == sloos.ALFRED
        assert params["vintage_date"] == "2026-05-03,2026-05-04,2026-05-05"
        return (
            b"observation_date,DRTSCILM_20260503,DRTSCILM_20260504,DRTSCILM_20260505\n"
            b"1990-04-01,54.4,,\n2026-04-01,,,8.1\n",
            "a" * 64,
        )

    edition = {
        "survey_label_month": "2026-04-01",
        "board_table_update_date_et": "2026-05-04",
        "board_chart_update_date_et": "2026-05-04",
        "board_chart_percent": "8.1",
        "response_count_percent_rounded": "8.1",
    }
    sloos.check_vintages(response, [edition])
    assert not edition["date_level_agreement"] and edition["alfred_day_before"] is None
    assert edition["crosschecked_date_et"] == "2026-05-05"
    conflicting = {**edition, "response_count_percent_rounded": "8.2"}
    sloos.check_vintages(response, [conflicting])
    assert conflicting["crosschecked_date_et"] is None


def test_opening_coverage_excludes_same_day_edition_and_exposes_conflicts():
    bounds = {"start": "2026-05-04", "end": "2026-05-06"}
    dates = [date(2026, 2, 2), date(2026, 5, 4)]
    editions = [
        {"board_table_update_date_et": day.isoformat(), "crosschecked_date_et": checked}
        for day, checked in zip(dates, ("2026-02-02", "2026-05-05"), strict=True)
    ]
    result = sloos.opening_coverage(schedule(**bounds), bounds, editions, dates)
    first, second, third = result["openings"].values()
    assert first["same_day_edition_excluded"]
    assert first["prior_dated_edition"] == "2026-02-02"
    assert first["prior_dated_edition_verified"]
    assert second["prior_dated_edition"] == "2026-05-04"
    assert not second["prior_dated_edition_verified"]
    assert third["prior_dated_edition_verified"]


@pytest.mark.parametrize(
    ("survey", "release_day", "expected"),
    [
        (date(2024, 7, 1), "August 5, 2024", datetime(2024, 8, 5, 18, tzinfo=UTC)),
        (date(2026, 1, 1), "February 2, 2026", datetime(2026, 2, 2, 19, tzinfo=UTC)),
    ],
)
def test_sloos_board_cover_and_calendar_bind_the_correct_edition_and_utc_clock(
    tmp_path, monkeypatch, survey, release_day, expected
):
    text = f"For release at 2:00 p.m. ET\n{release_day}\n{survey:%B %Y} {clock.SURVEY}"
    cover = clock.cover_clock(text, survey)
    assert cover == expected
    with pytest.raises(ValueError, match="no unique release clock"):
        clock.cover_clock(text + text, survey)
    with pytest.raises(ValueError, match="no unique release clock"):
        clock.cover_clock(text, date(2025, 1, 1))

    day = datetime.strptime(release_day, "%B %d, %Y").date()

    def slots(*args, release_name, **kwargs):
        assert release_name == f"{clock.SURVEY} (SLOOS)"
        html = (
            f"<title>Federal Reserve Board - Calendar: {day:%B %Y}</title>"
            '<div class="row"><div class="col-xs-2"><p>2:01 p.m.</p></div>'
            f'<div class="col-xs-7"><p>{release_name}</p></div>'
            f'<div class="col-xs-3"><p>{day.day}</p></div></div>'
        )
        return clock.fed_calendar.release_slots(
            html.encode(), day.replace(day=1), release_name=release_name
        ), {}

    monkeypatch.setattr(clock, "cover_evidence", lambda *args, **kwargs: (cover, {}))
    monkeypatch.setattr(clock.fed_calendar, "monthly_archive", slots)
    edition = {
        "survey_label_month": survey.isoformat(),
        "board_table_update_date_et": day.isoformat(),
        "board_chart_update_date_et": day.isoformat(),
        "board_receipts_sha256": {},
        "crosschecked_date_et": day.isoformat(),
    }
    with pytest.raises(ValueError, match="Board PDF, calendar and survey pages disagree"):
        clock.edition_evidence(
            tmp_path.resolve(), tmp_path.resolve(), edition, edition, fetch=False
        )


def test_sloos_opening_keeps_the_dated_vintage_and_exact_release_as_separate_clocks():
    editions = [
        {
            "survey_label_month": "2025-10-01",
            "scheduled_release_date_et": "2025-11-03",
            "scheduled_release_at_utc": "2025-11-03T19:00:00+00:00",
            "first_date_with_both_series_et": "2025-11-03",
        },
        {
            "survey_label_month": "2026-01-01",
            "scheduled_release_date_et": "2026-02-02",
            "scheduled_release_at_utc": "2026-02-02T19:00:00+00:00",
            "first_date_with_both_series_et": "2026-02-03",
        },
    ]
    rows = clock.opening_rows(schedule("2025-11-03", "2026-02-04"), editions)
    assert rows["2025-11-03"]["same_day_release_after_cutoff"]
    assert rows["2025-11-03"]["same_day_edition_pair_in_dated_vintage"]
    assert rows["2025-11-03"]["latest_scheduled_edition"] is None
    assert rows["2026-02-02"]["latest_scheduled_edition"] == "2025-10-01"
    assert rows["2026-02-02"]["latest_scheduled_edition_prior_date_pair"]
    assert rows["2026-02-03"]["latest_scheduled_edition"] == "2026-01-01"
    assert not rows["2026-02-03"]["latest_scheduled_edition_prior_date_pair"]
    assert rows["2026-02-04"]["latest_scheduled_edition_prior_date_pair"]


def test_sloos_pair_requires_both_matching_readings_in_the_same_date_vintage():
    standards = {
        "board_chart_percent": "5.3",
        "alfred_on_board_date": "5.3",
        "alfred_day_after": "5.4",
        "crosschecked_date_et": "2026-02-02",
    }
    demand = {
        "board_chart_percent": "16.1",
        "alfred_on_board_date": None,
        "alfred_day_after": "16.1",
        "crosschecked_date_et": "2026-02-03",
    }
    day = date(2026, 2, 2)
    assert clock.first_paired_vintage(day, (standards, demand)) is None
    unchanged = {**standards, "alfred_day_after": "5.30"}
    assert clock.first_paired_vintage(day, (unchanged, demand)) == "2026-02-03"
