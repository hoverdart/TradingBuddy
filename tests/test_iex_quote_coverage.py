import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_iex_quote_coverage import FIELDS, quote_coverage  # noqa: E402

MARK = pd.Timestamp("2026-12-01T15:02:00Z")
END = MARK + pd.Timedelta(seconds=5)


def quotes(rows):
    return pd.DataFrame(
        [(MARK + pd.Timedelta(milliseconds=offset), bid, ask, 1, 1) for offset, bid, ask in rows],
        columns=["event_time", *FIELDS],
    )


def test_first_quote_after_target_controls_eligibility():
    report = quote_coverage(quotes([(250, 51, 50), (300, 50, 51), (1000, 50, 51)]), MARK, END)
    assert report["250"]["status"] == "unusable_quote"
    assert (
        report["250"]["first_event_time_utc"] == (MARK + pd.Timedelta(milliseconds=250)).isoformat()
    )
    assert report["1000"]["status"] == "present"


def test_quote_wait_boundary_ambiguity_and_exclusive_end():
    report = quote_coverage(quotes([(1000, 50, 51), (1000, 50, 52)]), MARK, END)
    assert report["250"]["status"] == "ambiguous_timestamp"
    assert report["1000"]["status"] == "ambiguous_timestamp"
    report = quote_coverage(quotes([(1001, 50, 51), (1001, 50, 51)]), MARK, END)
    assert report["250"]["status"] == "outside_wait"
    assert report["1000"]["status"] == "present"
    report = quote_coverage(quotes([(5000, 50, 51)]), MARK, END)
    assert report == {"250": {"status": "no_observation"}, "1000": {"status": "no_observation"}}
