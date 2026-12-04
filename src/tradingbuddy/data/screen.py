"""Mechanical price, spread, coverage and predeclared liquidity screen."""

from math import isfinite
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from tradingbuddy.data.access import checked_files
from tradingbuddy.data.calendar import schedule


def propose_splits(common_days: list[str]) -> dict[str, Any]:
    days = sorted(set(common_days))
    if len(days) < 6:
        return {"status": "blocked", "reason": "fewer than six common sessions"}
    # 4:1:1 allocation keeps every session in exactly one chronological period.
    first = len(days) * 4 // 6
    second = len(days) * 5 // 6
    groups = {
        "exploration": days[:first],
        "validation": days[first:second],
        "holdout": days[second:],
    }
    return {
        "status": "provisional",
        "basis": "common coverage only; 4:1:1 sessions",
        "periods": {
            name: {"start": group[0], "end": group[-1], "sessions": len(group)}
            for name, group in groups.items()
        },
    }


def quote_spread_summary(
    paths: list[Path], start: str, end: str, sampled_days: list[str]
) -> dict[str, Any]:
    files = [str(file) for path in paths for file in checked_files(path, collection=True)]
    required_days = sorted(day for day in sampled_days if start <= day <= end)
    if not files:
        return {
            "median_spread_bps": None,
            "valid_quotes": 0,
            "missing_sample_days": required_days,
            "invalid_quotes": 0,
        }
    # DuckDB aggregates Parquet directly, avoiding loading years of quotes into Python.
    with duckdb.connect() as connection:
        connection.execute("SET memory_limit='512MB'")
        identities = connection.execute(
            "SELECT count(DISTINCT (symbol, feed, adjustment)) FROM read_parquet(?)", [files]
        ).fetchone()[0]
        if identities > 1:
            raise ValueError("Mixed symbol, feed, or adjustment in quote series")
        query = """
            WITH eligible AS (
                SELECT *,
                    strftime(timezone('America/New_York', event_time), '%H:%M:%S') AS local_time
                FROM read_parquet(?) WHERE session_date BETWEEN ? AND ? AND regular_session
            ), windowed AS (
                SELECT *, bid > 0 AND ask > 0 AND isfinite(bid) AND isfinite(ask)
                    AND bid <= ask AS valid
                FROM eligible WHERE local_time >= '10:00:00' AND local_time < '15:30:00'
            )
            SELECT median(10000.0 * (ask-bid) / ((ask+bid)/2)) FILTER (WHERE valid) AS median,
                   count(*) FILTER (WHERE valid) AS valid_count,
                   count(*) FILTER (WHERE NOT valid OR valid IS NULL) AS invalid_count,
                   list(DISTINCT session_date) FILTER (WHERE valid) AS days
            FROM windowed
        """
        median, valid, invalid, days = connection.execute(query, [files, start, end]).fetchone()
    return {
        "median_spread_bps": median,
        "valid_quotes": valid,
        "invalid_quotes": invalid,
        "missing_sample_days": sorted(set(required_days) - set(days or [])),
    }


def listing_verified(evidence: dict[str, Any], start: str, end: str, as_of: str) -> bool | None:
    required = {
        "source_url",
        "checked_at",
        "continuous_listing_from",
        "continuous_listing_through",
        "continuous_listing",
        "no_pending_structural_changes",
    }
    if not required.issubset(evidence):
        return None
    if not str(evidence["source_url"]).startswith("https://"):
        return None
    if str(evidence["checked_at"])[:10] != as_of:
        return None
    if (
        str(evidence["continuous_listing_from"]) > start
        or str(evidence["continuous_listing_through"]) < end
    ):
        return None
    return (
        evidence["continuous_listing"] is True and evidence["no_pending_structural_changes"] is True
    )


def screen_candidates(inputs: dict[str, dict[str, Any]], config: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for symbol in config["candidates"]:
        item = inputs.get(symbol, {})
        price, spread = item.get("latest_price"), item.get("median_spread_bps")
        cov = item.get("research_coverage_fraction")
        checks = {
            "price": price <= config["max_share_price"] if price is not None else None,
            "spread": spread <= config["max_median_spread_bps"] if spread is not None else None,
            "coverage": cov >= config["min_research_coverage_fraction"]
            if cov is not None
            else None,
            "listing_and_structure": item.get("listing_verified"),
            "quality": item.get("quality_pass"),
            "quote_sample_complete": item.get("quote_sample_complete"),
        }
        status = (
            "fail" if False in checks.values() else "unknown" if None in checks.values() else "pass"
        )
        rows.append({"symbol": symbol, **item, "criteria": checks, "status": status})
    survivors = [row for row in rows if row["status"] == "pass"]
    liquidity_missing = any(row.get("median_daily_dollar_volume") is None for row in survivors)
    ranked = sorted(
        survivors,
        key=lambda row: (
            -(row.get("median_daily_dollar_volume") or 0),
            config["candidates"].index(row["symbol"]),
        ),
    )
    unresolved = any(row["status"] == "unknown" for row in rows) or liquidity_missing
    chosen = ranked[0]["symbol"] if ranked and not unresolved else None
    return {
        "rows": rows,
        "ranking": [row["symbol"] for row in ranked],
        "proposed_symbol": chosen,
        "tie_break": config["tie_break"],
        "exact_tie_break": config["exact_tie_break"],
        "status": "incomplete_evidence" if unresolved else "proposed" if chosen else "no_survivors",
        "next_action": "review_account_size"
        if not survivors and not unresolved
        else "user_review_required",
    }


def bar_screen_inputs(frame: pd.DataFrame, exploration: dict[str, str], end: str) -> dict[str, Any]:
    from tradingbuddy.data.validate import single_series

    single_series(frame)
    regular = frame[frame["regular_session"]].sort_values("event_time")
    latest = regular[regular.session_date == end]
    close_time = schedule(end, end).iloc[0]["close"] - pd.Timedelta(minutes=1)
    last = latest[latest.event_time == close_time]
    selected = regular[
        regular.session_date.between(exploration["start"], exploration["end"])
    ].copy()
    selected["dollar_volume"] = selected["close"] * selected["volume"]
    daily = selected.groupby("session_date")["dollar_volume"].sum(min_count=1)
    price = last["close"].iloc[-1] if not last.empty else None
    dollar_volume = daily.median() if not daily.empty else None
    return {
        "latest_price": float(price) if pd.notna(price) and isfinite(price) and price > 0 else None,
        "median_daily_dollar_volume": float(dollar_volume)
        if pd.notna(dollar_volume) and isfinite(dollar_volume)
        else None,
    }
