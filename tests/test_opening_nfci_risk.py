import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_nfci_risk as audit  # noqa: E402

from tradingbuddy.data.calendar import schedule  # noqa: E402


def test_release_list_stops_at_its_footer_and_rejects_an_incomplete_table():
    body = (
        b"Release: Chicago Fed National Financial Conditions Index\n"
        b"File Created: ignored\nRelease Dates:\n----------\n"
        b"2026-05-20\n2026-05-28\n----------\n"
    )
    assert audit.release_dates(body) == (date(2026, 5, 20), date(2026, 5, 28))
    with pytest.raises(ValueError, match="incomplete"):
        audit.release_dates(body.removesuffix(b"----------\n"))
    with pytest.raises(ValueError, match="duplicated"):
        audit.release_dates(body.replace(b"2026-05-28", b"2026-05-20"))


def test_releases_keep_the_first_observed_friday_and_distinguish_a_revision_only_release():
    first, repeated, delayed = (date(2026, 5, n) for n in (20, 21, 28))
    older, prior, latest = (date(2026, 5, n) for n in (8, 15, 22))
    versions = {
        first: {older: Decimal("-0.1"), prior: Decimal("-0.2")},
        repeated: {prior: Decimal("-0.22")},
        delayed: {prior: Decimal("-0.24"), latest: Decimal("-0.25")},
    }
    evidence, revision_only = audit.release_evidence(
        (first, repeated, delayed), versions, versions[delayed]
    )
    assert revision_only == [repeated.isoformat()]
    assert older not in evidence
    assert evidence[prior]["first_observed_vintage"] == first.isoformat()
    assert evidence[prior]["revised_in_end_of_window_vintage"]
    assert evidence[latest]["first_observed_vintage"] == delayed.isoformat()
    assert evidence[latest]["vintage_lag_calendar_days"] == 6
    assert not evidence[latest]["revised_in_end_of_window_vintage"]


def test_same_date_vintage_remains_separate_from_prior_date_for_the_opening():
    release, next_release = date(2026, 5, 20), date(2026, 5, 28)
    by_release = {release: "2026-05-15", next_release: "2026-05-22"}
    sessions = schedule("2026-05-27", "2026-05-29")
    result = {
        row.Index.date().isoformat(): audit.opening_check(row, by_release, [release, next_release])
        for row in sessions.itertuples()
    }
    same_day = result["2026-05-28"]
    assert same_day["opening_cutoff_utc"] == "2026-05-28T14:00:00+00:00"
    assert same_day["latest_new_reference_before_opening_date"] == "2026-05-15"
    assert same_day["latest_new_reference_including_opening_date"] == "2026-05-22"
    assert same_day["opening_date_vintage_adds_reference"]
    assert result["2026-05-29"]["latest_new_reference_before_opening_date"] == "2026-05-22"
    summary = audit.summarize(result)
    assert summary["distinct_fridays_used_by_strictly_earlier_vintages"] == 2
    assert summary["opening_dates_with_a_new_reference_in_same_date_vintage"] == ["2026-05-28"]
