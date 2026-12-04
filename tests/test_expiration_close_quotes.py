import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_expiration_close_quotes as expiration  # noqa: E402
from compare_iex_opening_quotes import quote_request  # noqa: E402


def test_closing_windows_match_eastern_time_and_exclude_the_close():
    october = expiration.session_windows(date(2026, 10, 16))
    november = expiration.session_windows(date(2026, 11, 20))
    assert october["preceding_reference"] == (
        pd.Timestamp("2026-10-16T19:49:00Z"),
        pd.Timestamp("2026-10-16T19:50:00Z"),
    )
    start, close = november["final_regular_minute"]
    assert start == pd.Timestamp("2026-11-20T20:59:00Z")
    assert close == pd.Timestamp("2026-11-20T21:00:00Z")
    assert quote_request("SPY", start, close)["end"] == "2026-11-20T20:59:59.999999999+00:00"
    with pytest.raises(ValueError, match="full equity session"):
        expiration.session_windows(date(2026, 11, 27))


def test_closing_quote_comparison_keeps_feed_and_empty_minutes_separate(tmp_path, monkeypatch):
    day = date(2026, 11, 20)
    now = pd.Timestamp("2026-12-04T19:50:00Z")
    called = []

    def read(path, symbol, start, end, finished, _client, *, feed):
        assert feed == "sip" and finished == end
        assert path.parent.parent == tmp_path / expiration.ARCHIVE / feed / str(day)
        called.append(path)
        row = {"bp": 100, "ap": 101, "bs": 1, "as": 1, "bx": "P", "ax": "Q"}
        if path.parent.name == "preceding_reference" and symbol == "XLF":
            return [], {"request": {"feed": feed}}
        if path.parent.name == "final_regular_minute":
            row["ap"] = 102
        return [(start, row)], {"request": {"feed": feed}}

    monkeypatch.setattr(expiration, "history_rows", read)
    windows = expiration.read_day(tmp_path, day, object(), now, feed="sip")
    assert len(called) == 4
    assert windows["preceding_reference"]["symbols"]["XLF"]["status"] == "empty"
    spy_spreads = windows["final_regular_minute"]["symbols"]["SPY"]["spread_sampling"]
    assert spy_spreads["sampled_seconds"] == 1
    assert expiration.spread_changes(windows) == {"SPY": 98.517314}
