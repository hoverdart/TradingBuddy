import sys
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_close_auctions as auction  # noqa: E402


def test_arca_close_uses_the_early_close_and_keeps_late_event_time():
    close = schedule("2019-11-29", "2019-11-29").close.iloc[0]
    row = {"x": "P", "c": "6", "t": "2019-11-29T18:00:00.010Z", "s": 100, "p": 51.23}
    assert auction.arca_close([row], close) == ("present", 10_000_000, Fraction("51.23"))
    late = {**row, "t": "2019-11-29T22:00:00Z"}
    assert auction.arca_close([late], close) == ("present", 14_400_000_000_000, Fraction("51.23"))


def test_arca_close_rejects_other_venues_invalid_and_conflicting_candidates():
    close = pd.Timestamp("2019-08-12T20:00:00Z")
    row = {"x": "P", "c": "6", "t": "2019-08-12T20:00:00.005Z", "s": 100, "p": 50.1}
    assert auction.arca_close([{**row, "x": "T"}, {**row, "c": "M"}], close)[0] == "missing"
    assert auction.arca_close([row, {**row, "p": 50.2}], close)[0] == "ambiguous"
    for invalid in (
        {**row, "s": 99},
        {**row, "p": 0},
        {**row, "t": "2019-08-12T19:59:59Z"},
        {**row, "t": "2019-08-13T04:00:00Z"},
    ):
        assert auction.arca_close([invalid], close) == ("unusable", None, None)


def test_closing_rows_keep_null_and_reject_duplicates_across_pages():
    calendar = {"2019-08-12": pd.Timestamp("2019-08-12T20:00:00Z")}
    page = {"auctions": {"XLC": [{"d": "2019-08-12", "c": None}]}}
    assert auction.closing_rows([page], calendar) == {"XLC": {"2019-08-12": []}}
    with pytest.raises(ValueError, match="Duplicate or off-calendar auction date"):
        auction.closing_rows([page, page], calendar)
    with pytest.raises(ValueError, match="Duplicate or off-calendar auction date"):
        auction.closing_rows([page], {})
