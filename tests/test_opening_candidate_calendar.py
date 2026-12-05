import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_candidate_calendar as audit  # noqa: E402
import audit_opening_candidate_cohort as cohort  # noqa: E402
import audit_opening_candidate_vintage_overlap as overlap  # noqa: E402


def compare(day, prior, *, rate_dates=None, prior_vintage=False):
    funding_exceptions = []
    if rate_dates is not None:
        funding_exceptions.append(
            {
                "opening_date_et": day,
                "previous_equity_session_et": prior,
                "latest_historical_effective_dates": rate_dates,
            }
        )
    return audit.join_sessions(
        audit.schedule(day, day),
        {date.fromisoformat(day): date.fromisoformat(prior)},
        {"missing_prior_closes": [], "decision_sessions_with_both_daily_closes": 1},
        {
            "missing_previous_equity_session_rates": [],
            "effective_date_calendar_exceptions": funding_exceptions,
            "both_rates_present_for_previous_equity_session": 1,
            "latest_historical_dates_match": int(
                rate_dates is None or rate_dates["SOFR"] == rate_dates["EFFR"]
            ),
        },
        {"both_maturities_on_previous_equity_session": 1},
        {
            "required_pairs_in_prior_calendar_vintage": int(prior_vintage),
            "opening_checks": {
                day: {
                    "prior_equity_session_et": prior,
                    "treasury_maturities_present": ["2y", "10y"],
                    "prior_vintage_pair_present": prior_vintage,
                }
            },
        },
    )


def test_historical_same_date_pair_requires_the_latest_funding_dates_to_match():
    day = "2025-04-21"
    rows = compare(
        day,
        "2025-04-17",
        rate_dates={"SOFR": "2025-04-17", "EFFR": "2025-04-18"},
        prior_vintage=True,
    )
    assert rows[day]["alfred_prior_calendar_vintage_pair_present"]
    assert rows[day]["opening_cutoff_utc"] == "2025-04-21T14:00:00+00:00"
    assert rows[day]["all_inputs_for_exact_prior_equity_date"]
    assert not rows[day]["all_candidate_input_dates_present"]
    result = audit.summarize(rows)
    assert result["dates_where_funding_rule_changes_common_coverage"] == [day]
    assert result["regular_joint_calendar_with_alfred_prior_date_evidence"] == []


def test_newer_matched_funding_date_and_early_close_are_explicit():
    regular = "2025-01-10"
    early = "2025-12-24"
    rows = {
        **compare(
            regular,
            "2025-01-08",
            rate_dates={"SOFR": "2025-01-09", "EFFR": "2025-01-09"},
        ),
        **compare(early, "2025-12-23"),
    }
    assert rows[regular]["opening_cutoff_utc"] == "2025-01-10T15:00:00+00:00"
    assert rows[regular]["all_candidate_input_dates_present"]
    assert rows[early]["all_candidate_input_dates_present"]
    result = audit.summarize(rows)
    assert result["early_close_sessions"] == [early]
    assert result["all_candidate_input_dates_present"] == 2
    assert result["regular_sessions_all_candidate_input_dates_present"] == 1
    assert result["funding_latest_date_is_different_on_common_regular_calendar"] == [regular]


def test_archive_fingerprint_requires_reproduced_evidence(tmp_path):
    source = SimpleNamespace(ARCHIVE=Path("source"), audit=lambda *_: {"ready": True})
    path = tmp_path / source.ARCHIVE / "coverage.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"ready": True}))
    report, digest = audit.verified_source(tmp_path, tmp_path, source)
    assert report == {"ready": True}
    assert digest == sha256(path.read_bytes()).hexdigest()
    path.write_text(json.dumps({"ready": False}))
    with pytest.raises(ValueError, match="disagrees with its source receipts"):
        audit.verified_source(tmp_path, tmp_path, source)


def test_joint_prior_day_overlap_requires_matching_latest_funding_and_dated_vix():
    day = "2026-04-08"
    base = {
        "opening_cutoff_utc": "2026-04-08T14:00:00+00:00",
        "nfci_reference_friday": "2026-03-27",
        "nfci_first_vintage_date": "2026-04-01",
    }
    vix = {
        "prior_vintage_close_matches_cboe": True,
        "opening_vintage_vix_matches_cboe": True,
        "decision_date_vintage_includes_session_close": True,
    }
    rates = {
        "prior_session_pair_in_opening_date_alfred_vintage": True,
        "exact_equity_session_lags": {
            lag: {"prior_vintage_matches_latest_treasury_pair": lag != "1"} for lag in overlap.LAGS
        },
    }
    prior_funding = {
        "latest_effective_dates": {"SOFR": "2026-04-06", "EFFR": "2026-04-06"},
        "latest_effective_dates_match": True,
        "latest_pair_matches_ny_fed_export_dates": False,
        "different_values_from_ny_fed_export_at_latest_date": [],
    }
    funding = {
        "prior_calendar_date": prior_funding,
        "opening_calendar_date": {"latest_pair_matches_ny_fed_export_dates": True},
    }

    row = overlap.date_evidence(day, base, vix, rates, funding)
    assert row["prior_day_overlap_for_earlier_inputs_by_treasury_lag"] == {
        "1": False,
        "2": True,
        "3": True,
    }
    assert row["prior_day_matched_funding_age_calendar_days"] == 2
    assert not row["required_funding_pair_in_prior_day_vintage"]

    prior_funding["latest_effective_dates"]["SOFR"] = "2026-04-02"
    prior_funding["latest_effective_dates_match"] = False
    row = overlap.date_evidence(day, base, vix, rates, funding)
    assert not any(row["prior_day_overlap_for_earlier_inputs_by_treasury_lag"].values())
    assert row["prior_day_matched_funding_age_calendar_days"] is None

    prior_funding["latest_effective_dates"]["SOFR"] = "2026-04-06"
    prior_funding["latest_effective_dates_match"] = True
    vix["prior_vintage_close_matches_cboe"] = None
    row = overlap.date_evidence(day, base, vix, rates, funding)
    assert not any(row["prior_day_overlap_for_earlier_inputs_by_treasury_lag"].values())
    summary = overlap.summarize({day: row})
    assert summary["vix_in_prior_day_vintage_and_agrees_with_cboe"] == 0
    assert summary["overlap_by_opening_date_for_dated_legs"] == 1
    assert summary["overlap_with_opening_vix_vintage_containing_own_close"] == 1


def test_comparison_cohort_keeps_feeds_and_earlier_vintages_separate():
    calendar = audit.schedule("2025-11-26", "2025-11-28")
    regular, early = "2025-11-26", "2025-11-28"
    reference = "2025-11-14"
    macro, vintages = {}, {}
    for session in calendar.itertuples():
        day = session.Index.date().isoformat()
        cutoff = (session.open + timedelta(minutes=30)).isoformat()
        macro[day] = {
            "opening_cutoff_utc": cutoff,
            "regular_session": day == regular,
            "cboe_prior_pair_present": True,
            "treasury_prior_pair_present": True,
            "funding_latest_dates_match": True,
            "alfred_prior_calendar_vintage_pair_present": day == early,
        }
        vintages[day] = {
            "opening_cutoff_utc": cutoff,
            "regular_session": day == regular,
            "latest_new_reference_before_opening_date": reference,
            "opening_date_vintage_adds_reference": day == regular,
        }
    weekly = {reference: {"first_observed_vintage": "2025-11-19"}}
    coverage = {
        feed: {
            symbol: {"sessions": {day: {"first_30": feed == "sip"} for day in (regular, early)}}
            for symbol in cohort.BAR_SERIES
        }
        for feed in cohort.FEEDS
    }
    rows = cohort.cohort_rows(calendar, macro, vintages, weekly, coverage)
    summary, groups = cohort.summarize(rows)
    assert groups == {reference: [regular]}
    assert summary["regular_openings_with_all_candidate_dates_and_first_30_minutes"] == {
        "sip": {"XLF": 1, "paired": 1},
        "iex": {"XLF": 0, "paired": 0},
    }
    assert summary["regular_joint_dates_with_prior_day_treasury_vintage"] == 0
    assert summary["regular_joint_dates_with_new_same_date_nfci_vintage"] == 1

    weekly[reference]["first_observed_vintage"] = regular
    with pytest.raises(ValueError, match="NFCI vintage must precede the opening date"):
        cohort.cohort_rows(calendar, macro, vintages, weekly, coverage)
