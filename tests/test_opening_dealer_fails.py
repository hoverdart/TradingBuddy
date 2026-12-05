import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_dealer_fails as fails  # noqa: E402


def response(rows):
    return json.dumps({"pd": {"timeseries": rows}}).encode()


def values(reference, deliver, receive, deliver_change, receive_change):
    return [
        {"asofdate": reference, "keyid": series, "value": value}
        for series, value in zip(
            fails.SERIES.values(), (deliver, receive, deliver_change, receive_change), strict=True
        )
    ]


def test_dealer_fails_keep_reported_change_distinct_from_current_level_difference():
    first, second = date(2025, 2, 26), date(2025, 3, 5)
    data = values(first.isoformat(), "150", "90", "N/A", "N/A")
    data += values(second.isoformat(), "140", "91", "-12", "1")
    weeks = fails.fail_weeks(response(data), first, second)

    assert fails.change_checks(weeks, first) == {"deliver": "unavailable", "receive": "unavailable"}
    assert fails.change_checks(weeks, second) == {"deliver": "differs", "receive": "matches"}
    assert weeks[second]["deliver_published_change"] == -12


def test_dealer_fails_reject_partial_or_nonconsecutive_reference_weeks():
    first, last = date(2025, 2, 26), date(2025, 3, 12)
    data = values(first.isoformat(), "150", "90", "3", "4")
    data += values(last.isoformat(), "140", "91", "-10", "1")

    with pytest.raises(ValueError, match="reference weeks have a gap"):
        fails.fail_weeks(response(data), first, last)
    with pytest.raises(ValueError, match="Missing Treasury settlement-fail series"):
        fails.fail_weeks(response(data[:-1]), first, last)


def test_nominal_release_uses_local_clock_across_start_of_daylight_saving_time():
    assert fails.nominal_release(date(2025, 2, 26)).isoformat() == "2025-03-06T21:15:00+00:00"
    assert fails.nominal_release(date(2025, 3, 5)).isoformat() == "2025-03-13T20:15:00+00:00"
