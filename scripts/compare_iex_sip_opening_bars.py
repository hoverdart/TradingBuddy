"""Measure price and volume differences at coincident Huber bar inputs."""

import argparse

import pandas as pd
from check_iex_quote_coverage import BAR_COVERAGE_SHA256
from check_iex_training_coverage import IEX_ARCHIVE, MINUTE
from rebuild_huber_fit import (
    FIRST_SESSION,
    LAST_SESSION,
    REPO,
    SYMBOLS,
    TRAINING,
    bound_json,
    training_path,
)

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters, read_snapshot
from tradingbuddy.data.snapshots import verify_snapshot
from tradingbuddy.research.registration import publish

PRICES = ("open", "high", "low", "close")


def input_times(calendar, dates):
    wanted = set(dates)
    opening, prior_closes = [], []
    previous_close = None
    for session, timing in calendar.iterrows():
        if session.date().isoformat() in wanted:
            if previous_close is None or timing.close - timing.open != 390 * MINUTE:
                raise ValueError("Opening date is missing full-session or prior-close context")
            opening.extend(pd.date_range(timing.open + MINUTE, periods=30, freq="min"))
            prior_closes.append(previous_close)
        previous_close = timing.close
    if len(prior_closes) != len(dates):
        raise ValueError("Opening dates differ from the calendar")
    return pd.DatetimeIndex(opening), pd.DatetimeIndex(prior_closes)


def bar_inputs(frame, times):
    regular = frame.loc[frame.regular_session].set_index("bar_end")
    if not regular.index.is_unique or not times.isin(regular.index).all():
        raise ValueError("Minute ends are missing or ambiguous")
    selected = regular.loc[times]
    if not (
        selected.available_at.eq(selected.index)
        & (selected.event_time + MINUTE).eq(selected.index)
        & selected.volume.gt(0)
    ).all():
        raise ValueError("Unusable bar at a matched opening input")
    return selected


def load_bars(record, symbol, feed):
    root = REPO / (IEX_ARCHIVE if feed == "iex" else TRAINING)
    path = training_path(REPO / record["snapshot"])
    if path.parent != root:
        raise ValueError(f"Unexpected {feed} archive location for {symbol}")
    training_path(path / "manifest.json")
    manifest = verify_snapshot(path)
    if (
        (manifest["symbol"], manifest["feed"], manifest["kind"], manifest["adjustment"])
        != (symbol, feed, "bars", "raw")
        or manifest["request_parameters"]
        != bar_parameters(symbol, feed, FIRST_SESSION, LAST_SESSION)
        or manifest["checksum"] != record["checksum"]
    ):
        raise ValueError(f"Changed {feed} archive for {symbol}")
    frame = read_snapshot(path)
    if not (frame.symbol.eq(symbol) & frame.feed.eq(feed) & frame.adjustment.eq("raw")).all():
        raise ValueError(f"Mixed {feed} series for {symbol}")
    return frame


def price_agreement(iex, sip):
    cents = (iex - sip).abs() * 100
    return {
        "exact_matches": int(iex.eq(sip).sum()),
        "median_absolute_cents": round(float(cents.median()), 4),
        "p95_absolute_cents": round(float(cents.quantile(0.95)), 4),
    }


def audit():
    root = REPO / IEX_ARCHIVE
    coverage = bound_json(root / "coverage.json", BAR_COVERAGE_SHA256)["feeds"]
    dates = sorted(
        set(coverage["iex"]["eligible_dates_for_both_symbols"])
        & set(coverage["sip"]["eligible_dates_for_both_symbols"])
    )
    if not dates:
        raise ValueError("No common coverage-eligible opening dates")
    opening, prior_closes = input_times(schedule(FIRST_SESSION, LAST_SESSION), dates)
    symbols = {}
    for symbol in SYMBOLS:
        iex, sip = (
            load_bars(coverage[feed]["symbols"][symbol], symbol, feed) for feed in ("iex", "sip")
        )
        iex_opening, sip_opening = (bar_inputs(frame, opening) for frame in (iex, sip))
        symbols[symbol] = {
            "opening_prices": {
                field: price_agreement(iex_opening[field], sip_opening[field]) for field in PRICES
            },
            "prior_close": price_agreement(
                bar_inputs(iex, prior_closes).close, bar_inputs(sip, prior_closes).close
            ),
            "opening_iex_to_sip_median_volume_ratio": round(
                float((iex_opening.volume / sip_opening.volume).median()), 6
            ),
        }
    report = {
        "coverage_sha256": BAR_COVERAGE_SHA256,
        "common_opening_dates": len(dates),
        "opening_bars_per_symbol": len(opening),
        "prior_closes_per_symbol": len(prior_closes),
        "symbols": symbols,
    }
    destination = root / "bar-value-comparison.json"
    publish(destination, report)
    return destination, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        destination, report = audit()
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(f"Compared {report['opening_bars_per_symbol']} matched opening minutes per symbol.")
    print(f"Comparison receipt: {destination.relative_to(REPO)}")


if __name__ == "__main__":
    main()
