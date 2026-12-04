import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.snapshots import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_whole_share_sizing as sizing  # noqa: E402


def test_whole_share_rounding_and_displayed_depth_are_separate_limits():
    row = sizing.whole_share_capacity(Decimal("304.91"), 100, 100_000)
    assert row["one_share_step_percentage_points"] == "0.304910"
    assert row["whole_shares_at_full_budget"] == 327
    assert row["cash_left_at_full_budget_usd"] == "294.43"
    assert not row["shown_ask_covers_whole_share_budget"]
    assert row["initial_exposure_at_shown_ask_percent"] == "30.491000"

    below_one_share = sizing.whole_share_capacity(Decimal("120"), 100, 100)
    assert below_one_share["whole_shares_at_full_budget"] == 0
    assert below_one_share["target_rounding_gap_supremum_percentage_points"] == "100.000000"
    assert below_one_share["initial_exposure_at_shown_ask_percent"] == "0.000000"


def test_quote_requires_matching_evidence_and_converts_2019_round_lots(tmp_path, monkeypatch):
    day = "2019-01-02"
    mark = pd.Timestamp("2019-01-02T14:32:00Z")
    event = "2019-01-02T14:32:00.000000001+00:00"
    archive = tmp_path / f"{day}-quotes.json"
    archive.write_text("request envelope", encoding="utf-8")
    coverage = {
        "source_hashes": {f"{day}-quotes": sha256(archive)},
        "decisions": {
            day: {
                "opening_mark_utc": mark.isoformat(),
                "first_quote_in_five_seconds": {
                    "events": 1,
                    "first_event_at_utc": event,
                    "status": "present",
                },
            }
        },
    }
    ask = Decimal("304.9100000000000000001")
    quote = {"t": event, "bp": 304, "ap": ask, "bs": 4, "as": 2}
    rows = [quote]

    def pages(path, kind, params, client, *, parse_float):
        assert path == archive
        assert kind == "quotes" and params["feed"] == "sip" and client is None
        assert parse_float is Decimal
        return [{"quotes": {"SPY": rows}}]

    monkeypatch.setattr(sizing, "archived_pages", pages)
    assert sizing.quote_input(tmp_path, coverage, day, mark) == (pd.Timestamp(event), ask, 200)

    rows.append({**quote, "ap": Decimal("304.91")})
    with pytest.raises(ValueError, match="Unverified first SPY quote"):
        sizing.quote_input(tmp_path, coverage, day, mark)

    archive.write_text("changed envelope", encoding="utf-8")
    with pytest.raises(ValueError, match="SPY quote archive changed"):
        sizing.quote_input(tmp_path, coverage, day, mark)
