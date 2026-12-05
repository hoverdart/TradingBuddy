import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.snapshots import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_opening_depth as depth  # noqa: E402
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
    archive.write_text('{"kind": "quotes"}', encoding="utf-8")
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

    def pages(capture, source_name, kind, params, *, parse_float):
        assert capture == {"kind": "quotes"} and source_name == archive.name
        assert kind == "quotes" and params["feed"] == "sip"
        assert parse_float is Decimal
        return [{"quotes": {"SPY": rows}}]

    monkeypatch.setattr(sizing, "decode_archived_pages", pages)
    assert sizing.quote_input(tmp_path, coverage, day, mark) == (pd.Timestamp(event), ask, 200)

    rows.append({**quote, "ap": Decimal("304.91")})
    with pytest.raises(ValueError, match="Unverified first SPY quote"):
        sizing.quote_input(tmp_path, coverage, day, mark)

    archive.write_text("changed envelope", encoding="utf-8")
    with pytest.raises(ValueError, match="SPY quote archive changed"):
        sizing.quote_input(tmp_path, coverage, day, mark)


def test_opening_depth_preserves_the_two_event_clocks_and_budget_limits(tmp_path, monkeypatch):
    day = "2019-01-02"
    mark = pd.Timestamp("2019-01-02T14:32:00Z")
    before_at = mark - pd.Timedelta(nanoseconds=1)
    after_at = mark + pd.Timedelta(nanoseconds=1)
    last_status = {"status": "two_sided", "latest_event_at_utc": before_at.isoformat()}
    ask = Decimal("300")
    coverage = {"source_hashes": {f"{day}-quotes": "after"}}
    boundary = {
        "cutoff_utc": mark.isoformat(),
        "latest_at_or_before_cutoff": last_status,
        "first_in_window_from_cutoff": {"first_event_at_utc": after_at.isoformat()},
        "at_or_before_archive_sha256": "before",
        "after_archive_sha256": "after",
    }

    def history(path, symbols, cutoff, feed, client):
        assert path == tmp_path / depth.BOUNDARY_ARCHIVE / f"{day}-before.json"
        assert (symbols, cutoff, feed, client) == (("SPY",), mark, "sip", None)
        return {"SPY": [(before_at, {"ap": ask, "as": 1})]}, {
            "statuses": {"SPY": last_status},
            "receipt_sha256": "before",
        }

    monkeypatch.setattr(depth, "quote_history", history)
    monkeypatch.setattr(depth, "quote_input", lambda *args: (after_at, ask, 400))
    result = depth.session_depth(tmp_path, coverage, boundary, day, mark)
    before = result["last_event_before_cutoff"]
    after = result["first_usable_event_after_cutoff"]
    assert before["quote_event_at_utc"] == before_at.isoformat()
    assert after["quote_event_at_utc"] == after_at.isoformat()
    assert before["displayed_ask_shares"] == 100
    assert after["displayed_ask_shares"] == 400
    assert (
        before["cash_budgets_usd"]["1000"]
        == after["cash_budgets_usd"]["1000"]
        == {
            "whole_shares_affordable": 3,
            "whole_shares_supported_at_displayed_ask": 3,
        }
    )
    assert before["cash_budgets_usd"]["100000"] == {
        "whole_shares_affordable": 333,
        "whole_shares_supported_at_displayed_ask": 100,
    }
    assert after["cash_budgets_usd"]["100000"] == {
        "whole_shares_affordable": 333,
        "whole_shares_supported_at_displayed_ask": 333,
    }

    boundary["first_in_window_from_cutoff"]["first_event_at_utc"] = mark.isoformat()
    monkeypatch.setattr(depth, "quote_input", lambda *args: (mark, ask, 400))
    with pytest.raises(ValueError, match="do not straddle"):
        depth.session_depth(tmp_path, coverage, boundary, day, mark)
