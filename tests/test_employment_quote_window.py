import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_employment_quote_window as quotes  # noqa: E402


def test_employment_reference_skips_the_thanksgiving_early_close(tmp_path):
    assert quotes.reference_session() == date(2026, 11, 20)
    mark = quotes.anchor(quotes.RELEASE)
    assert mark.isoformat() == "2026-12-04T13:30:00+00:00"
    before_historical_receipt = mark + quotes.WINDOW + quotes.HISTORICAL_DELAY
    with pytest.raises(ValueError, match="still pending"):
        quotes.audit(tmp_path, before_historical_receipt - timedelta(microseconds=1), fetch=True)
    assert not list(tmp_path.iterdir())


def test_exact_release_quote_counts_after_and_excludes_the_final_boundary():
    mark = quotes.anchor(quotes.RELEASE)
    start, end = mark - quotes.WINDOW, mark + quotes.WINDOW
    unlocked = {"bp": 100, "ap": 101, "as": 2, "bs": 3}
    locked = {**unlocked, "ap": 100}
    one_sided = {**unlocked, "bs": 0}
    rows = [(start, unlocked), (mark, locked), (mark, one_sided), (end, unlocked)]

    result = quotes.summarize(rows, start, mark, end)
    assert result["before"] == {
        "quote_updates": 1,
        "two_sided_updates": 1,
        "median_spread_bps": 99.502488,
    }
    assert result["after"] == {
        "quote_updates": 2,
        "two_sided_updates": 1,
        "median_spread_bps": 0,
    }
    assert result["at_end_excluded"] == 1
    assert quotes.summarize([], start, mark, end)["before"]["median_spread_bps"] is None
