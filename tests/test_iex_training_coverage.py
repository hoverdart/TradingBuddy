import sys
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_iex_training_coverage import MINUTE, opening_coverage  # noqa: E402
from compare_iex_sip_opening_bars import bar_inputs, input_times, price_agreement  # noqa: E402


def test_opening_grid_can_use_a_short_session_close_but_needs_every_opening_minute():
    calendar = schedule("2026-12-23", "2026-12-28")
    short_session = calendar.iloc[1]
    monday = calendar.iloc[2]
    day = "2026-12-28"
    expected = set(pd.date_range(monday.open + MINUTE, periods=30, freq="min"))

    usable = expected | {short_session.close}
    assert opening_coverage(calendar, usable) == ({day}, {day})
    assert opening_coverage(calendar, usable - {monday.open + MINUTE}) == (set(), {day})
    assert opening_coverage(calendar, usable - {short_session.close}) == ({day}, set())


def test_price_comparison_uses_matching_complete_input_clocks():
    calendar = schedule("2026-12-23", "2026-12-28")
    opening, prior = input_times(calendar, ["2026-12-28"])
    assert len(opening) == 30 and opening[0] == calendar.open.iloc[-1] + MINUTE
    assert list(prior) == [calendar.close.iloc[-2]]
    frame = pd.DataFrame(
        {
            "regular_session": True,
            "bar_end": opening,
            "available_at": opening,
            "event_time": opening - MINUTE,
            "close": 50.0,
            "volume": 1,
        }
    )
    first = bar_inputs(frame, opening).close
    frame.loc[0, "close"] = 50.01
    second = bar_inputs(frame, opening).close
    assert price_agreement(first, second)["exact_matches"] == 29
    frame.loc[0, "available_at"] = opening[0] + MINUTE
    with pytest.raises(ValueError, match="Unusable bar"):
        bar_inputs(frame, opening)
