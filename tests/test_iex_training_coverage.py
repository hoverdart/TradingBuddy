import sys
from pathlib import Path

import pandas as pd

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_iex_training_coverage import MINUTE, opening_coverage  # noqa: E402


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
