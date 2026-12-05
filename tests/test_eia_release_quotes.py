import importlib
from pathlib import Path

import pytest


@pytest.fixture
def quote_audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_eia_release_quotes")


def test_calendar_pairs_use_the_previous_full_non_release_session(quote_audit):
    receipts = {
        "expected_editions": 3,
        "verified_editions": 3,
        "unexpected_archive_release_dates": [],
        "editions": {
            "2026-01-21": {"status": "verified", "scheduled_release_utc": "2026-01-21T15:30:00Z"},
            "2026-01-22": {"status": "verified", "scheduled_release_utc": "2026-01-22T17:00:00Z"},
            "2026-03-11": {"status": "verified", "scheduled_release_utc": "2026-03-11T14:30:00Z"},
        },
    }
    _, holiday, daylight = quote_audit.paired_marks(receipts)
    day, mark = holiday["comparison"]
    assert str(day) == "2026-01-20"
    assert mark.isoformat() == "2026-01-20T17:00:00+00:00"
    day, mark = daylight["comparison"]
    assert str(day) == "2026-03-10"
    assert mark.isoformat() == "2026-03-10T14:30:00+00:00"


def test_pairs_without_all_four_spreads_keep_their_coverage_in_the_report(quote_audit):
    def market(before, after):
        row = {"status": "observed"}
        for side, value in (("before", before), ("after", after)):
            row[side] = {
                "spread_sampling": {
                    "median_by_second_bps": value,
                    "sampled_seconds": 0 if value is None else 55,
                }
            }
        return {"symbols": dict.fromkeys(quote_audit.SYMBOLS, row)}

    pairs = [
        {"release": market(1, 4), "comparison": market(2, 3)},
        {"release": market(1, None), "comparison": market(2, 3)},
    ]
    report = quote_audit.summarize_pairs(pairs)["XLE"]
    assert report["archives_by_status"] == {"observed": 4, "empty": 0, "unavailable": 0}
    assert report["pairs_with_all_four_spread_samples"] == 1
    assert report["median_release_minus_comparison_spread_change_bps"] == 2
    assert report["windows"]["release"]["after"] == {
        "windows_with_spread_samples": 1,
        "median_sampled_seconds": 27.5,
        "median_of_window_spread_medians_bps": 4,
    }
