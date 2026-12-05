import sys
from pathlib import Path

import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_spy_issuer_availability as spy  # noqa: E402
import check_spy_monthly_inputs as monthly  # noqa: E402


def test_close_available_for_monthly_formation_can_miss_daily_cutoff():
    calendar = schedule(spy.FIRST_CLOSE, spy.closes.SPY_END)
    as_of = spy.closes.parse_time("2027-02-01T15:00:00Z")
    baseline = {
        "available_at_utc": "2027-01-04T14:32:00.000001Z",
        "source_sha256": "dec",
        "source_receipt_sha256": "dec-receipt",
        "price": "100.01",
    }
    first = {**baseline, "available_at_utc": "2027-01-28T14:32:00Z", "price": "100.02"}
    exact = {
        **first,
        "available_at_utc": "2027-02-01T14:32:00Z",
        "source_sha256": "jan27-revised",
        "source_receipt_sha256": "jan27-revised-receipt",
        "price": "100.03",
    }
    late = {**exact, "available_at_utc": "2027-02-01T14:32:00.000001Z", "price": "100.04"}
    versions = {
        "2026-12-31": {"SPY": [baseline]},
        "2027-01-27": {"SPY": [first, exact, late]},
        "2027-01-29": {"SPY": [late]},
    }
    report = spy.close_coverage({"versions": versions}, calendar, as_of)
    assert report["daily_next_open"]["2026-12-31"]["status"] == "unobserved_at_cutoff"
    assert report["daily_next_open"]["2026-12-31"]["selected_close_by_cutoff"] is None
    assert report["daily_next_open"]["2027-01-27"]["status"] == "observed_by_cutoff"
    assert report["daily_next_open"]["2027-01-27"]["selected_close_by_cutoff"] == first
    monthly = report["january_formation"]
    assert monthly["cutoff_utc"] == "2027-02-01T14:32:00+00:00"
    assert monthly["required_closes"] == 20
    assert monthly["observed_by_cutoff"] == 2
    assert monthly["selected_closes_by_cutoff"] == {"2026-12-31": baseline, "2027-01-27": exact}
    assert monthly["unobserved_sessions_et"][-1] == "2027-01-29"
    assert monthly["cutoff_elapsed"]

    earlier = spy.closes.parse_time("2027-02-01T14:31:59.999999Z")
    earlier_report = spy.close_coverage({"versions": versions}, calendar, earlier)
    assert not earlier_report["january_formation"]["cutoff_elapsed"]
    assert earlier_report["january_formation"]["selected_closes_by_cutoff"]["2027-01-27"] == first
    assert earlier_report["daily_next_open"]["2027-01-29"]["first_receipt_utc"] is None


def test_daily_close_retains_stale_post_close_response_and_excludes_a_late_close():
    calendar = schedule(spy.FIRST_CLOSE, spy.closes.SPY_END)
    stale_at = "2026-12-07T14:32:00Z"
    late_at = "2026-12-07T14:32:00.000001Z"
    stale = {
        "available_at_utc": stale_at,
        "session_date_et": "2026-12-03",
        "source_receipt_sha256": "stale-receipt",
    }
    late = {
        "available_at_utc": late_at,
        "session_date_et": "2026-12-04",
        "source_sha256": "late-close",
    }
    report = {
        "versions": {"2026-12-04": {"SPY": [late]}},
        "successful_receipts": {
            "SPY": {
                "2026-12-04T20:59:59Z": {**stale, "available_at_utc": "2026-12-04T20:59:59Z"},
                stale_at: stale,
                late_at: late,
            }
        },
    }
    daily = spy.close_coverage(report, calendar, spy.closes.parse_time(late_at))["daily_next_open"]
    target = daily["2026-12-04"]
    assert target["status"] == "unobserved_at_cutoff"
    assert target["latest_post_close_response_status"] == "other_session_listed"
    assert target["latest_successful_post_close_response_by_cutoff"] == stale
    assert target["selected_close_by_cutoff"] is None
    before_sample = spy.close_coverage(
        report, calendar, spy.closes.parse_time("2026-12-05T00:00:00Z")
    )["daily_next_open"]["2026-12-04"]
    assert before_sample["status"] == "cutoff_pending"
    assert before_sample["latest_post_close_response_status"] == "no_successful_response"


def test_combined_inputs_compare_at_the_same_cutoffs_and_keep_formation_pending(tmp_path):
    calendar = schedule(spy.FIRST_CLOSE, spy.closes.SPY_END)
    as_of = spy.closes.parse_time("2026-12-07T14:32:00Z")
    versions = {
        "2026-12-03": {
            "SPY": [{"available_at_utc": "2026-12-04T14:32:00Z", "source_sha256": "close"}]
        },
    }
    issuer = {
        "as_of_utc": as_of.isoformat(),
        **spy.close_coverage({"versions": versions}, calendar, as_of),
    }
    effr = monthly.cash.audit(tmp_path, as_of)
    rate = {
        "effective_date": "2026-12-03",
        "available_at_utc": "2026-12-04T14:32:00+00:00",
        "percent_rate": "4.01",
        "revision_indicator": "",
        "source_sha256": "rate",
        "source_receipt_sha256": "rate-receipt",
    }
    effr["openings"]["2026-12-04"].update(latest_rate_observed=rate, calendar_day_age=1)

    coverage = monthly.combine_coverage(issuer, effr)
    december_4 = coverage["daily_openings"]["2026-12-04"]
    assert december_4["status"] == "observed"
    assert december_4["previous_close"]["session_et"] == "2026-12-03"
    assert december_4["previous_close"]["first_receipt_source_sha256"] == "close"
    assert december_4["effr"]["latest_observation"] == rate
    assert coverage["daily_openings"]["2026-12-07"]["unobserved_inputs_at_cutoff"] == [
        "issuer_close",
        "effr_observation",
    ]
    assert coverage["daily_openings"]["2026-12-08"]["status"] == "pending"
    assert coverage["january_formation"]["status"] == "pending"

    effr["openings"]["2026-12-04"]["cutoff_utc"] = "2026-12-04T14:32:01+00:00"
    with pytest.raises(ValueError, match="same cutoffs"):
        monthly.combine_coverage(issuer, effr)


def test_distribution_cutoff_includes_exact_receipt_and_excludes_later_version():
    calendar = schedule(spy.FIRST_CLOSE, spy.closes.SPY_END)
    as_of = spy.closes.parse_time("2026-12-31T18:00:00Z")
    baseline_at = "2026-12-18T14:28:00Z"
    exact_at = "2026-12-18T14:32:00Z"
    removed_at = "2026-12-18T14:32:00.000001Z"
    unchanged_at = "2026-12-31T14:28:00Z"
    later_at = "2026-12-31T14:33:00Z"
    official = {"payable_date": "2027-01-29", "exact_amount": "1.23"}
    receipts = {
        at: {
            "available_at_utc": at,
            "source_sha256": body,
            "source_receipt_sha256": f"archive:{at}",
        }
        for at, body in (
            (baseline_at, "missing"),
            (exact_at, "original"),
            (removed_at, "missing"),
            (unchanged_at, "missing"),
            (later_at, "late"),
        )
    }
    report = {
        "successful_receipts": {"SPY": receipts},
        "versions": {
            "SPY": {
                "2026-12-18": [
                    {
                        "observed_at_utc": exact_at,
                        "issuer_record": official,
                        "source_sha256": "original",
                    },
                    {
                        "observed_at_utc": removed_at,
                        "issuer_record": None,
                        "source_sha256": "missing",
                    },
                ],
                "2026-12-31": [
                    {
                        "observed_at_utc": later_at,
                        "issuer_record": official,
                        "source_sha256": "late",
                    },
                ],
            }
        },
    }
    result = spy.distribution_coverage(report, calendar, as_of)
    regular = result["2026-12-18"]
    assert (
        regular["observed_by_cutoff"] and regular["issuer_response_status"] == "distribution_listed"
    )
    assert regular["payable_date_seen_by_cutoff"] == "2027-01-29"
    assert regular["latest_successful_response_by_cutoff"] == receipts[exact_at]
    assert regular["selected_issuer_version_by_cutoff"] == {
        "observed_at_utc": exact_at,
        "issuer_record": official,
        "source_sha256": "original",
        "source_receipt_sha256": receipts[exact_at]["source_receipt_sha256"],
    }
    conditional = result["2026-12-31"]
    assert not conditional["observed_by_cutoff"]
    assert conditional["issuer_response_status"] == "distribution_not_listed"
    assert conditional["latest_version_receipt_by_cutoff_utc"] is None
    assert conditional["latest_successful_response_by_cutoff"] == receipts[unchanged_at]
    assert conditional["selected_issuer_version_by_cutoff"] is None

    before = spy.distribution_coverage(
        report, calendar, spy.closes.parse_time("2026-12-18T14:31:59.999999Z")
    )["2026-12-18"]
    assert not before["cutoff_elapsed"]
    assert before["latest_successful_response_by_cutoff"] == receipts[baseline_at]
    assert before["issuer_response_status"] == "distribution_not_listed"
    unsampled = spy.distribution_coverage(
        report, calendar, spy.closes.parse_time("2026-12-18T14:27:59.999999Z")
    )["2026-12-18"]
    assert unsampled["issuer_response_status"] == "no_successful_response"
    assert unsampled["latest_successful_response_by_cutoff"] is None

    receipts[exact_at]["source_sha256"] = "different-body"
    with pytest.raises(ValueError, match="distribution version receipt disagrees"):
        spy.distribution_coverage(report, calendar, as_of)
