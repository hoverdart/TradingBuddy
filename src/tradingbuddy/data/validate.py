"""Quality checks only. No return, indicator, or strategy computations."""

import json
from typing import Any

import numpy as np
import pandas as pd

from tradingbuddy.data.calendar import expected_minutes


def single_series(frame: pd.DataFrame) -> None:
    for column in ("symbol", "feed", "adjustment"):
        if column in frame and frame[column].nunique(dropna=False) > 1:
            raise ValueError(f"Mixed {column} in one series")


def _invalid_positive_rows(values: pd.DataFrame) -> pd.Series:
    invalid = ~np.isfinite(values) | (values <= 0)
    return invalid.fillna(True).any(axis=1)


def coverage(frame: pd.DataFrame, start: str, end: str) -> dict[str, Any]:
    single_series(frame)
    expected = expected_minutes(start, end)
    observed = pd.DatetimeIndex(pd.to_datetime(frame["event_time"], utc=True)).unique()
    present = expected.intersection(observed)
    expected_days = pd.Series(expected.tz_convert("America/New_York").date).value_counts()
    present_days = pd.Series(present.tz_convert("America/New_York").date).value_counts()
    days = [
        {
            "session_date": str(day),
            "expected_minutes": int(count),
            "present_minutes": int(present_days.get(day, 0)),
            "missing_minutes": int(count - present_days.get(day, 0)),
        }
        for day, count in sorted(expected_days.items())
    ]
    return {
        "expected_minutes": len(expected),
        "present_minutes": len(present),
        "missing_minutes": len(expected) - len(present),
        "coverage_fraction": len(present) / len(expected) if len(expected) else None,
        "days": days,
    }


def validate_bars(frame: pd.DataFrame, start: str, end: str) -> dict[str, Any]:
    single_series(frame)
    timestamps = pd.to_datetime(frame["event_time"], utc=True)
    prices = frame[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    volume = pd.to_numeric(frame["volume"], errors="coerce")
    invalid_prices = _invalid_positive_rows(prices)
    invalid_ohlc = (
        (prices.low > prices.high)
        | (prices.open < prices.low)
        | (prices.open > prices.high)
        | (prices.close < prices.low)
        | (prices.close > prices.high)
    )
    regular = expected_minutes(start, end)
    report = {
        "record_count": len(frame),
        "duplicates": int(timestamps.duplicated().sum()),
        "out_of_order": int((timestamps.diff().dropna() < pd.Timedelta(0)).sum()),
        "outside_regular_session": int((~timestamps.isin(regular)).sum()),
        "invalid_prices": int(invalid_prices.sum()),
        "invalid_ohlc": int(invalid_ohlc.sum()),
        "invalid_volume": int(((volume < 0) | ~np.isfinite(volume)).fillna(True).sum()),
        "zero_volume": int((volume == 0).sum()),
        **coverage(frame, start, end),
    }
    report["quality_pass"] = not any(
        report[key]
        for key in (
            "duplicates",
            "out_of_order",
            "outside_regular_session",
            "invalid_prices",
            "invalid_ohlc",
            "invalid_volume",
        )
    )
    report["decision_data_ready"] = (
        report["quality_pass"] and report["missing_minutes"] == 0 and report["zero_volume"] == 0
    )
    return report


def validate_quotes(frame: pd.DataFrame, start: str, end: str) -> dict[str, Any]:
    single_series(frame)
    ts = pd.to_datetime(frame["event_time"], utc=True)
    prices = frame[["bid", "ask"]].apply(pd.to_numeric, errors="coerce")
    invalid = _invalid_positive_rows(prices)
    minutes = expected_minutes(start, end)
    report = {
        "record_count": len(frame),
        "duplicate_quote_keys": int(
            frame.duplicated(subset=["event_time", "bid", "ask", "bid_size", "ask_size"]).sum()
        ),
        "out_of_order": int((ts.diff().dropna() < pd.Timedelta(0)).sum()),
        "outside_regular_session": int((~ts.dt.floor("min").isin(minutes)).sum()),
        "invalid_prices": int(invalid.sum()),
        "crossed_quotes": int((prices.bid > prices.ask).sum()),
        "locked_quotes": int((prices.bid == prices.ask).sum()),
    }
    report["quality_pass"] = not any(
        report[key]
        for key in (
            "out_of_order",
            "outside_regular_session",
            "invalid_prices",
            "crossed_quotes",
        )
    )
    return report


def adjustment_consistency(raw: pd.DataFrame, adjusted: pd.DataFrame) -> dict[str, Any]:
    single_series(raw)
    single_series(adjusted)
    for key in ("symbol", "feed"):
        if set(raw[key]) != set(adjusted[key]):
            raise ValueError("Adjustment comparison must use the same symbol and feed")
    if raw.event_time.duplicated().any() or adjusted.event_time.duplicated().any():
        return {"status": "blocked", "reason": "duplicate timestamps"}
    merged = raw.merge(
        adjusted, on="event_time", suffixes=("_raw", "_adjusted"), how="outer", indicator=True
    )
    paired = merged[merged._merge == "both"]
    ratios = pd.DataFrame(
        {
            name: paired[f"{name}_adjusted"] / paired[f"{name}_raw"]
            for name in ("open", "high", "low", "close")
        }
    )
    invalid = _invalid_positive_rows(ratios)
    # Price rounding can differ slightly across OHLC values.
    unequal = (ratios.max(axis=1) - ratios.min(axis=1)) > (ratios.mean(axis=1).abs() * 0.001)
    return {
        "status": "checked",
        "unmatched_timestamps": int((merged._merge != "both").sum()),
        "invalid_factors": int(invalid.sum()),
        "inconsistent_ohlc_factors": int(unequal.sum()),
        "note": "Adjustment-factor quality only; not a return calculation",
    }


def reconcile_splits(
    raw: pd.DataFrame,
    split_adjusted: pd.DataFrame,
    actions: pd.DataFrame,
    *,
    adjustment_as_of: str,
) -> dict[str, Any]:
    basic = adjustment_consistency(raw, split_adjusted)
    if basic["status"] != "checked":
        return basic
    merged = raw.merge(split_adjusted, on="event_time", suffixes=("_raw", "_adjusted"))
    factor = pd.Series(1.0, index=merged.index)
    count = 0
    future_actions = 0
    for record in actions.to_dict("records"):
        if record["action_type"] not in {"forward_splits", "reverse_splits", "unit_splits"}:
            continue
        action = json.loads(record["action_json"])
        if not all(action.get(key) is not None for key in ("new_rate", "old_rate", "ex_date")):
            return {"status": "blocked", "reason": "split terms incomplete"}
        if pd.Timestamp(action["ex_date"]).date() > pd.Timestamp(adjustment_as_of).date():
            future_actions += 1
            continue
        new, old = float(action["new_rate"]), float(action["old_rate"])
        if new <= 0 or old <= 0:
            return {"status": "blocked", "reason": "invalid split ratio"}
        before = (
            merged.event_time.dt.tz_convert("America/New_York").dt.date
            < pd.Timestamp(action["ex_date"]).date()
        )
        factor.loc[before] *= old / new
        count += 1
    observed = merged.close_adjusted / merged.close_raw
    price_bad = ~np.isclose(observed, factor, rtol=0.001, atol=1e-8)
    volume_bad = ~np.isclose(merged.volume_adjusted, merged.volume_raw / factor, rtol=0.001, atol=1)
    return {
        **basic,
        "adjustment_as_of": adjustment_as_of,
        "split_events": count,
        "future_split_events_not_applied": future_actions,
        "price_factor_mismatches": int(price_bad.sum()),
        "volume_factor_mismatches": int(volume_bad.sum()),
        "limitation": "Corporate action completeness is not guaranteed by the vendor",
    }
