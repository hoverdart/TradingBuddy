from datetime import timedelta

import pandas as pd
import pytest

from tradingbuddy.data.calendar import expected_minutes
from tradingbuddy.data.replay import load_replay_session


def session_frame():
    starts = expected_minutes("2026-09-25", "2026-09-25")
    return pd.DataFrame(
        {
            "event_time": starts,
            "bar_start": starts,
            "bar_end": starts + pd.Timedelta(minutes=1),
            "available_at": starts + pd.Timedelta(minutes=1),
            "session_date": "2026-09-25",
            "symbol": "TEST",
            "feed": "iex",
            "adjustment": "raw",
            "regular_session": True,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 100,
            "retrieval_time": starts[-1] + pd.Timedelta(days=1),
            "availability_basis": "historical_bar_end_assumption",
            "vendor_response_hash": "fixture",
        }
    )


def test_approved_replay_only_exposes_completed_bars(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    snapshot.mkdir(parents=True)
    frame = session_frame()
    monkeypatch.setattr(
        "tradingbuddy.data.replay.verify_snapshot",
        lambda _: {"symbol": "TEST", "feed": "iex", "adjustment": "raw"},
    )
    monkeypatch.setattr("tradingbuddy.data.replay.load_analysis", lambda _: frame)
    clock = load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")
    first = frame.event_time.iloc[0].to_pydatetime()
    assert clock.visible_bars(first) == ()
    assert len(clock.visible_bars(first + timedelta(minutes=1))) == 1

    monkeypatch.setattr("tradingbuddy.data.replay.load_analysis", lambda _: frame.iloc[1:])
    with pytest.raises(ValueError, match="missing or invalid"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


def test_replay_rejects_holdout_before_read(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "holdout" / "bars-TEST"
    snapshot.mkdir(parents=True)

    def unexpected(_):
        pytest.fail("holdout was read")

    monkeypatch.setattr("tradingbuddy.data.replay.verify_snapshot", unexpected)
    with pytest.raises(ValueError, match="Restricted"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")
