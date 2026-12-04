import sys
from pathlib import Path

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_spy_issuer_availability as spy  # noqa: E402


def test_close_available_for_monthly_formation_can_miss_daily_cutoff():
    calendar = schedule(spy.FIRST_CLOSE, spy.closes.SPY_END)
    as_of = spy.closes.parse_time("2027-02-01T15:00:00Z")
    versions = {
        "2026-12-31": {"SPY": [{"available_at_utc": "2027-01-04T14:32:00.000001Z"}]},
        "2027-01-27": {"SPY": [{"available_at_utc": "2027-01-28T14:32:00Z"}]},
        "2027-01-29": {"SPY": [{"available_at_utc": "2027-02-01T14:32:01Z"}]},
    }
    report = spy.close_coverage({"versions": versions}, calendar, as_of)
    assert report["daily_next_open"]["2026-12-31"]["status"] == "unobserved_at_cutoff"
    assert report["daily_next_open"]["2027-01-27"]["status"] == "observed_by_cutoff"
    monthly = report["january_formation"]
    assert monthly["cutoff_utc"] == "2027-02-01T14:32:00+00:00"
    assert monthly["required_closes"] == 20
    assert monthly["observed_by_cutoff"] == 2
    assert monthly["unobserved_sessions_et"][-1] == "2027-01-29"
    assert monthly["cutoff_elapsed"]


def test_distribution_cutoff_includes_exact_receipt_and_excludes_later_version():
    calendar = schedule(spy.FIRST_CLOSE, spy.closes.SPY_END)
    as_of = spy.closes.parse_time("2026-12-31T18:00:00Z")
    report = {
        "versions": {
            "SPY": {
                "2026-12-18": [
                    {
                        "observed_at_utc": "2026-12-18T14:32:00Z",
                        "issuer_record": {"payable_date": "2027-01-29"},
                    },
                    {"observed_at_utc": "2026-12-18T14:32:00.000001Z", "issuer_record": None},
                ],
                "2026-12-31": [
                    {"observed_at_utc": "2026-12-31T14:28:00Z", "issuer_record": None},
                    {
                        "observed_at_utc": "2026-12-31T14:33:00Z",
                        "issuer_record": {"payable_date": "2027-01-29"},
                    },
                ],
            }
        }
    }
    result = spy.distribution_coverage(report, calendar, as_of)
    assert result["2026-12-18"]["observed_by_cutoff"]
    assert result["2026-12-18"]["payable_date_seen_by_cutoff"] == "2027-01-29"
    assert not result["2026-12-31"]["observed_by_cutoff"]
    assert result["2026-12-31"]["latest_version_receipt_by_cutoff_utc"] == "2026-12-31T14:28:00Z"
