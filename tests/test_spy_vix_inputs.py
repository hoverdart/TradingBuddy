import sys
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_cboe_term_close_coverage as term  # noqa: E402
import audit_cboe_vix_tick_source as tick_source  # noqa: E402
import audit_spy_vix_inputs as vix  # noqa: E402
import audit_vix1d_source as vix1d  # noqa: E402


def test_opening_coverage_does_not_substitute_a_decision_day_vintage_for_an_earlier_one():
    previous = date(2019, 2, 28)
    session = date(2019, 3, 1)
    prior = vix.alfred_closes(
        b"observation_date,VIXCLS_20190228\n2019-02-28,.\n",
        day=previous,
        start=previous,
        end=session,
    )
    same_day = vix.alfred_closes(
        b"observation_date,VIXCLS_20190301\n2019-02-28,14.78\n2019-03-01,14.39\n",
        day=session,
        start=previous,
        end=session,
    )
    cboe = {previous: Decimal("14.78")}
    assert vix.opening_evidence(prior, same_day, cboe, previous, session) == {
        "prior_session_et": "2019-02-28",
        "cboe_close_present": True,
        "prior_vintage_has_required_close": False,
        "prior_vintage_close_matches_cboe": None,
        "decision_date_vintage_has_required_close": True,
        "decision_date_vintage_includes_session_close": True,
        "required_close_changed_between_vintages": None,
    }
    present = vix.opening_evidence(cboe, same_day, cboe, previous, session)
    assert present["prior_vintage_close_matches_cboe"] is True
    assert present["required_close_changed_between_vintages"] is False


def test_vix_vintage_rejects_a_nonmissing_observation_after_its_date():
    previous = date(2019, 2, 28)
    session = date(2019, 3, 1)
    with pytest.raises(ValueError, match="Invalid ALFRED VIX close"):
        vix.alfred_closes(
            b"observation_date,VIXCLS_20190228\n2019-03-01,14.39\n",
            day=previous,
            start=previous,
            end=session,
        )


def test_batched_vix_vintages_keep_late_and_revised_closes_in_their_own_columns():
    previous = date(2019, 2, 28)
    session = date(2019, 3, 1)
    later = date(2019, 3, 2)
    dates = (previous, session, later)
    body = (
        b"observation_date,VIXCLS_20190228,VIXCLS_20190301,VIXCLS_20190302\n"
        b"2019-02-28,.,14.78,14.78\n"
        b"2019-03-01,,14.38,14.39\n"
    )
    observed = vix.alfred_vintage_closes(body, dates, start=previous, end=session)
    assert observed == {
        previous: {},
        session: {previous: Decimal("14.78"), session: Decimal("14.38")},
        later: {previous: Decimal("14.78"), session: Decimal("14.39")},
    }
    with pytest.raises(ValueError, match="vintage columns"):
        vix.alfred_vintage_closes(body, dates[::-1], start=previous, end=session)
    with pytest.raises(ValueError, match="Invalid ALFRED VIX close"):
        vix.alfred_vintage_closes(
            body.replace(b"2019-03-01,,", b"2019-03-01,14.38,"), dates, start=previous, end=session
        )


def test_cboe_tick_sample_converts_offsets_and_keeps_the_summary_clock_separate():
    def zipped(name, content):
        with BytesIO() as stream:
            with ZipFile(stream, "w") as archive:
                archive.writestr(name, content)
            return stream.getvalue()

    tape = (
        "symbol,datetime,price,total_option_volume\nVIX,2024-09-03 02:29:31.321000-05:00,15.77,10\n"
    )
    name = "main_tick_20240903/main_tick_20240903.csv"
    summary = zipped(
        "main_eod_20240903.csv",
        "symbol,date,open,high,low,close,total_option_volume\n"
        "VIX,2024-09-03,15.76,21.99,15.71,20.72,10\n",
    )
    expected = Decimal("20.72")
    observed = tick_source.sample_evidence(zipped(name, tape), summary, expected)
    assert observed["last_dissemination_utc"] == "2024-09-03T07:29:31.321000+00:00"
    assert observed["serialized_tick_offsets"] == ["-0500"]
    assert observed["summary_close_matches_public_history"]
    assert not observed["last_sample_tick_matches_summary_close"]
    assert not observed["sample_reaches_reported_dissemination_end"]
    with pytest.raises(ValueError, match="timezone|offset|aware"):
        tick_source.sample_evidence(zipped(name, tape.replace("-05:00", "")), summary, expected)


def test_vix1d_daily_coverage_keeps_flat_prelaunch_rows_separate_from_launched_rows():
    start = date(2023, 4, 21)
    end = date(2023, 4, 24)
    tape = b"DATE,OPEN,HIGH,LOW,CLOSE\n04/21/2023,12,12,12,12\n04/24/2023,12,13,11,12\n"
    levels = vix1d.daily_levels(tape, start, end)
    for day, expected_equal in ((start, 1), (end, 0)):
        coverage = vix1d.period_coverage(levels, day, day)
        assert coverage["sessions_with_daily_rows"] == 1
        assert coverage["exchange_sessions_with_equal_ohlc"] == expected_equal
    with pytest.raises(ValueError, match="Invalid VIX1D daily levels"):
        vix1d.daily_levels(tape.replace(b"12,13,11,12", b"12,13,11,14"), start, end)
    with pytest.raises(ValueError, match="duplicate"):
        vix1d.daily_levels(tape + b"04/24/2023,12,13,11,12\n", start, end)


def test_term_close_coverage_requires_both_indices_on_the_same_prior_session():
    friday, monday, tuesday = map(date.fromisoformat, ("2026-12-04", "2026-12-07", "2026-12-08"))
    history = {"VIX": {friday: 16, monday: 17}, "VIX9D": {monday: 15, tuesday: 16}}
    previous = {monday: friday, tuesday: monday}
    coverage = term.prior_close_coverage([monday, tuesday], previous, history)

    assert coverage["decision_sessions_with_both_daily_closes"] == 1
    assert coverage["required_daily_closes_present"] == {"VIX": 2, "VIX9D": 1}
    assert coverage["missing_prior_closes"] == [
        {
            "decision_session_et": "2026-12-07",
            "required_session_et": "2026-12-04",
            "symbols": ["VIX9D"],
        }
    ]
    with pytest.raises(ValueError, match="previous exchange session"):
        term.prior_close_coverage([monday], {monday: monday}, history)
