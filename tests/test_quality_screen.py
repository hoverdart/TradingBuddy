import json
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.config import read_config
from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.calendar import expected_minutes
from tradingbuddy.data.screen import (
    bar_screen_inputs,
    listing_verified,
    propose_splits,
    quote_spread_summary,
    screen_candidates,
)
from tradingbuddy.data.snapshots import normalize
from tradingbuddy.data.validate import (
    adjustment_consistency,
    reconcile_splits,
    validate_bars,
    validate_quotes,
)


def frame(start="2026-09-25", end="2026-09-25"):
    timestamps = expected_minutes(start, end)
    return pd.DataFrame(
        {
            "event_time": timestamps,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1000.0,
            "symbol": "TEST",
            "feed": "iex",
            "adjustment": "raw",
            "regular_session": True,
            "session_date": timestamps.tz_convert("America/New_York").date.astype(str),
        }
    )


def test_quality_reports_gaps_duplicates_order_and_prices():
    data = frame()
    data = data.drop(index=10).reset_index(drop=True)
    data.loc[0, "open"] = -1
    data.loc[1, "volume"] = 0
    data = pd.concat([data, data.iloc[[0]]], ignore_index=True)
    report = validate_bars(data, "2026-09-25", "2026-09-25")
    assert report["missing_minutes"] == 1
    assert report["duplicates"] == 1 and report["out_of_order"] == 1
    assert report["invalid_prices"] == 2 and report["zero_volume"] == 1
    assert not report["quality_pass"] and not report["decision_data_ready"]


def test_complete_bar_grid_with_nullable_prices_or_volume_fails_quality():
    data = frame().astype({"open": "Float64", "volume": "Int64"})
    data.loc[0, "open"] = pd.NA
    data.loc[1, "volume"] = pd.NA
    report = validate_bars(data, "2026-09-25", "2026-09-25")
    assert report["missing_minutes"] == 0
    assert report["invalid_prices"] == report["invalid_volume"] == 1
    assert not report["quality_pass"] and not report["decision_data_ready"]


def test_off_grid_and_out_of_session_bars():
    data = frame().iloc[:2].copy()
    data.loc[0, "event_time"] += pd.Timedelta(seconds=1)
    data.loc[1, "event_time"] = pd.Timestamp("2026-09-25T20:00:00Z")
    report = validate_bars(data, "2026-09-25", "2026-09-25")
    assert report["outside_regular_session"] == 2
    assert report["present_minutes"] == 0


def test_mixed_feeds_rejected():
    data = frame()
    data.loc[0, "feed"] = "sip"
    with pytest.raises(ValueError, match="Mixed feed"):
        validate_bars(data, "2026-09-25", "2026-09-25")


def test_split_reconciliation():
    raw = frame("2026-09-24", "2026-09-25")
    adjusted = raw.copy()
    adjusted["adjustment"] = "split"
    before = adjusted.session_date < "2026-09-25"
    adjusted.loc[before, ["open", "high", "low", "close"]] /= 2
    adjusted.loc[before, "volume"] *= 2
    actions = pd.DataFrame(
        [
            {
                "action_type": "forward_splits",
                "action_json": json.dumps(
                    {"symbol": "TEST", "new_rate": 2, "old_rate": 1, "ex_date": "2026-09-25"}
                ),
            }
        ]
    )
    report = reconcile_splits(raw, adjusted, actions, adjustment_as_of="2026-09-25")
    assert report["price_factor_mismatches"] == report["volume_factor_mismatches"] == 0
    assert report["split_events"] == 1
    adjusted.loc[0, "close"] = 80
    assert (
        reconcile_splits(raw, adjusted, actions, adjustment_as_of="2026-09-25")[
            "price_factor_mismatches"
        ]
        == 1
    )
    assert adjustment_consistency(raw, adjusted)["inconsistent_ohlc_factors"] == 1
    adjusted.loc[0, "feed"] = "sip"
    with pytest.raises(ValueError):
        adjustment_consistency(raw, adjusted)


def test_adjustment_unmatched_and_duplicate():
    raw = frame()
    adjusted = raw.iloc[1:].copy()
    assert adjustment_consistency(raw, adjusted)["unmatched_timestamps"] == 1
    duplicate = pd.concat([raw, raw.iloc[:1]])
    assert adjustment_consistency(duplicate, adjusted)["status"] == "blocked"


def test_adjustment_counts_a_nullable_price_factor_as_invalid():
    raw = frame()
    adjusted = raw.astype({"close": "Float64"})
    adjusted.loc[0, "close"] = pd.NA
    result = adjustment_consistency(raw, adjusted)
    assert result["unmatched_timestamps"] == 0
    assert result["invalid_factors"] == 1


def quotes():
    payload = {
        "quotes": {
            "TEST": [
                {"t": "2026-09-25T14:00:00Z", "bp": 99.995, "ap": 100.005, "bs": 1, "as": 1},
                {"t": "2026-09-25T14:00:01Z", "bp": 101, "ap": 100, "bs": 1, "as": 1},
                {"t": "2026-09-25T13:59:59Z", "bp": 0, "ap": 100, "bs": 1, "as": 1},
            ]
        }
    }
    return normalize(
        Page(json.dumps(payload).encode(), payload, {}, "2026-09-28T00:00:00Z"),
        "quotes",
        "TEST",
        "iex",
        "not_applicable",
    )


def test_quote_quality_and_bounded_spread_aggregation(tmp_path):
    data = quotes()
    quality = validate_quotes(data, "2026-09-25", "2026-09-25")
    assert quality["crossed_quotes"] == 1 and quality["invalid_prices"] == 1
    assert quality["out_of_order"] == 1
    path = tmp_path / "quarantine" / "quotes.parquet"
    path.parent.mkdir()
    data.to_parquet(path)
    stats = quote_spread_summary([path], "2026-09-25", "2026-09-25", ["2026-09-25"])
    assert stats["median_spread_bps"] == pytest.approx(1)
    assert stats["valid_quotes"] == 1 and stats["invalid_quotes"] == 1  # Pre-window quote excluded.
    assert not stats["missing_sample_days"]


def test_quote_quality_rejects_a_nullable_bid():
    data = quotes().iloc[:1].astype({"bid": "Float64"})
    data.loc[0, "bid"] = pd.NA
    quality = validate_quotes(data, "2026-09-25", "2026-09-25")
    assert quality["invalid_prices"] == 1
    assert not quality["quality_pass"]


def test_screen_leaves_nullable_close_and_empty_liquidity_unresolved():
    day = "2026-09-25"
    data = frame().astype({"close": "Float64"})
    data["close"] = data.close.mask(data.close > 0)
    result = bar_screen_inputs(data, {"start": day, "end": day}, day)
    assert result == {"latest_price": None, "median_daily_dollar_volume": None}


def inputs(config):
    return {
        symbol: dict(
            latest_price=100,
            median_spread_bps=1,
            research_coverage_fraction=1,
            iex_missing_fraction=0.01,
            listing_verified=True,
            quality_pass=True,
            quote_sample_complete=True,
            median_daily_dollar_volume=1000,
        )
        for symbol in config["candidates"]
    }


def test_screen_ranking_and_exact_tie():
    config = read_config(Path("configs/instrument_screen_v0.yaml"))
    data = inputs(config)
    assert screen_candidates(data, config)["proposed_symbol"] == "SMH"
    data["SOXX"]["median_daily_dollar_volume"] = 2000
    assert screen_candidates(data, config)["proposed_symbol"] == "SOXX"
    data["SOXX"]["latest_price"] = 301
    assert screen_candidates(data, config)["proposed_symbol"] == "SMH"


@pytest.mark.parametrize(
    "field,value",
    [
        ("latest_price", 301),
        ("median_spread_bps", 2.1),
        ("research_coverage_fraction", 0.98),
        ("listing_verified", False),
    ],
)
def test_screen_all_fail(field, value):
    config = read_config(Path("configs/instrument_screen_v0.yaml"))
    data = inputs(config)
    for row in data.values():
        row[field] = value
    result = screen_candidates(data, config)
    assert result["status"] == "no_survivors"
    assert result["next_action"] == "review_account_size"
    assert len(result["rows"]) == 6


def test_unknown_candidate_blocks_confirmed_selection():
    config = read_config(Path("configs/instrument_screen_v0.yaml"))
    data = inputs(config)
    data["XLV"]["listing_verified"] = None
    result = screen_candidates(data, config)
    assert result["proposed_symbol"] is None and result["status"] == "incomplete_evidence"


def test_listing_evidence_requires_dates_and_source():
    evidence = dict(
        source_url="https://example.org/listing",
        checked_at="2026-09-28",
        continuous_listing_from="2024-09-25",
        continuous_listing_through="2026-09-25",
        continuous_listing=True,
        no_pending_structural_changes=True,
    )
    assert listing_verified(evidence, "2024-09-25", "2026-09-25", "2026-09-28") is True
    assert listing_verified({}, "2024-09-25", "2026-09-25", "2026-09-28") is None
    assert listing_verified(evidence, "2024-09-25", "2026-09-25", "2026-09-29") is None


def test_split_proposal_chronological_and_bar_only_screen():
    data = frame("2026-09-01", "2026-09-25")
    days = list(data.session_date.unique())
    result = propose_splits(days)
    periods = result["periods"]
    assert periods["exploration"]["end"] < periods["validation"]["start"]
    assert periods["validation"]["end"] < periods["holdout"]["start"]
    assert sum(period["sessions"] for period in periods.values()) == len(days)
    assert propose_splits(days[:5])["status"] == "blocked"
    stats = bar_screen_inputs(data, periods["exploration"], "2026-09-25")
    assert stats["latest_price"] == 100
    assert stats["median_daily_dollar_volume"] == 100 * 1000 * 390


def test_holdout_statistical_api_returns_aggregates_only(tmp_path):
    from tradingbuddy.data.holdout_stats import coverage_statistics, spread_statistics

    holdout = tmp_path / "data/holdout"
    holdout.mkdir(parents=True)
    frame().to_parquet(holdout / "bars.parquet")
    quotes().to_parquet(holdout / "quotes.parquet")
    result = coverage_statistics(holdout / "bars.parquet", "2026-09-25", "2026-09-25")
    assert result["coverage_fraction"] == 1
    assert "close" not in result and "event_time" not in result
    result = spread_statistics(holdout / "quotes.parquet")
    assert set(result) == {"valid_quotes", "median_spread_bps"}


def test_future_announced_split_does_not_adjust_history_early():
    raw = frame()
    actions = pd.DataFrame(
        [
            {
                "action_type": "forward_splits",
                "action_json": json.dumps(
                    {"symbol": "TEST", "new_rate": 2, "old_rate": 1, "ex_date": "2026-10-01"}
                ),
            }
        ]
    )
    report = reconcile_splits(raw, raw.copy(), actions, adjustment_as_of="2026-09-28")
    assert report["price_factor_mismatches"] == 0
    assert report["future_split_events_not_applied"] == 1
