import sys
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.calendar import expected_minutes, schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_approved_feed_coverage as audit  # noqa: E402


def test_feed_coverage_keeps_opening_and_closing_gaps_separate():
    day = "2026-05-29"
    minutes = expected_minutes(day, day)
    end = minutes + pd.Timedelta(minutes=1)
    bars = pd.DataFrame(
        {
            "event_time": minutes,
            "bar_start": minutes,
            "bar_end": end,
            "available_at": end,
            "availability_basis": "historical_bar_end_assumption",
            "received_time": None,
            "regular_session": True,
            "session_date": day,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1,
        }
    )
    iex_xlf = bars.copy()
    iex_xlf.loc[32, "volume"] = 0
    feeds = {
        "sip": {"XLF": bars, "SPY": bars},
        "iex": {"XLF": iex_xlf, "SPY": bars.iloc[:-1]},
    }
    calendar = schedule(day, day)
    result = audit.compare_coverage(calendar, feeds, day, day)

    assert result["sip"]["paired"]["sessions"][day]["complete_session"]
    iex = result["iex"]
    assert iex["XLF"]["sessions"][day]["closing_minute"]
    assert iex["SPY"]["sessions"][day]["first_35"]
    assert iex["paired"]["sessions"][day] == {
        "expected_minutes": 390,
        "missing_usable_minutes": 2,
        "first_30": True,
        "first_35": False,
        "closing_minute": False,
        "complete_session": False,
    }

    feeds["iex"]["XLF"] = iex_xlf.assign(available_at=end + pd.Timedelta(microseconds=1))
    with pytest.raises(ValueError, match="historical bar-end availability assumption"):
        audit.compare_coverage(calendar, feeds, day, day)
