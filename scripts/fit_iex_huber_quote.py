"""Fit the registered IEX-only Huber quote candidate on its original training dates."""

import argparse
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
from check_iex_quote_coverage import BAR_COVERAGE_SHA256
from check_iex_training_coverage import IEX_ARCHIVE
from evaluate_forward_huber_quote import features
from rebuild_huber_fit import (
    FIRST_SESSION,
    LAST_SESSION,
    REPO,
    SYMBOLS,
    bound_json,
    fit_huber,
    training_path,
)

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import read_snapshot
from tradingbuddy.data.snapshots import sha256, verify_snapshot
from tradingbuddy.research.registration import publish
from tradingbuddy.strategies.mandate import sell_fee

ID = "iex-huber-quote-fit-v1"
PROTOCOL = Path("research/registrations") / ID / "protocol.md"
QUOTE_COVERAGE_SHA256 = "f7329fded30f63fdcb9302077424db9049eb0c239fdb06362cecdd828ab0ce8d"


def registered_frame(root, record, *, symbol, kind):
    snapshot = training_path(REPO / record["snapshot"])
    if snapshot.parent != root:
        raise ValueError(f"Unexpected snapshot location for {symbol} {kind}")
    training_path(snapshot / "manifest.json")
    manifest = verify_snapshot(snapshot)
    provenance = manifest["symbol"], manifest["feed"], manifest["kind"], manifest["checksum"]
    if provenance != (symbol, "iex", kind, record["checksum"]):
        raise ValueError(f"Changed IEX source for {symbol} {kind}")
    frame = read_snapshot(snapshot)
    if not (frame.symbol.eq(symbol) & frame.feed.eq("iex")).all():
        raise ValueError(f"Mixed series in IEX snapshot {snapshot.name}")
    return frame


def selected_price(root, record, field):
    observation = record["coverage"]["250"]
    if observation["status"] != "present":
        raise ValueError("Training quote failed the registered selection rule")
    frame = registered_frame(root, record, symbol="XLF", kind="quotes")
    stamp = pd.Timestamp(observation["first_event_time_utc"])
    fields = ["bid", "ask", "bid_size", "ask_size"]
    selected = frame.loc[frame.event_time.eq(stamp), fields].drop_duplicates()
    if len(selected) != 1:
        raise ValueError("Training quote timestamp is missing or ambiguous")
    return Decimal(str(selected[field].iloc[0]))


def rebuild(root: Path):
    bars = bound_json(root / "coverage.json", BAR_COVERAGE_SHA256)
    quotes = bound_json(root / "quote-coverage.json", QUOTE_COVERAGE_SHA256)
    if quotes["bar_coverage_sha256"] != BAR_COVERAGE_SHA256 or quotes["feed"] != "iex":
        raise ValueError("Bar and quote receipts do not bind the same IEX training sample")
    days = quotes["pairs"]["250"]
    if days != sorted(set(days)) or not set(days) <= set(
        bars["feeds"]["iex"]["eligible_dates_for_both_symbols"]
    ):
        raise ValueError("Unexpected IEX training dates")
    calendar = schedule(FIRST_SESSION, LAST_SESSION)
    vectors = {}
    for symbol in SYMBOLS:
        record = bars["feeds"]["iex"]["symbols"][symbol]
        frame = registered_frame(root, record, symbol=symbol, kind="bars")
        if not frame.adjustment.eq("raw").all():
            raise ValueError("IEX training requires raw bars")
        vectors[symbol] = features(frame.loc[frame.regular_session], calendar)
    if not all(set(days) <= values.keys() for values in vectors.values()):
        raise ValueError("Rebuilt IEX features do not cover every declared training date")

    inputs = np.asarray([vectors["XLF"][day] + vectors["SPY"][day] for day in days])
    targets = []
    cost = Decimal("0.0002")
    quote_root = training_path(root / "quotes")
    for day in days:
        row = quotes["sessions"][day]
        ask = selected_price(quote_root, row["entry"], "ask")
        bid = selected_price(quote_root, row["exit"], "bid")
        sale = bid * (1 - cost)
        targets.append(float(sale - ask * (1 + cost) - sell_fee(sale, 1)))
    return fit_huber(days, inputs, np.asarray(targets))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        root = training_path(REPO / IEX_ARCHIVE)
        protocol = training_path(REPO / PROTOCOL)
        if not protocol.is_file():
            raise ValueError("IEX fit protocol is missing")
        dependencies = (
            "scripts/evaluate_forward_huber_quote.py",
            "scripts/rebuild_huber_fit.py",
            "src/tradingbuddy/strategies/mandate.py",
            "uv.lock",
        )
        fit = rebuild(root)
        destination = root / f"{ID}.json"
        publish(
            destination,
            {
                "id": ID,
                "feed": "iex",
                "artifact_type": "offline_training_fit",
                "bar_coverage_sha256": BAR_COVERAGE_SHA256,
                "quote_coverage_sha256": QUOTE_COVERAGE_SHA256,
                "protocol_sha256": sha256(protocol),
                "fitter_sha256": sha256(Path(__file__)),
                "dependency_checksums": {path: sha256(REPO / path) for path in dependencies},
                "fit": fit,
            },
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(
        f"Fit IEX Huber on {fit['dates']} examples with "
        f"{len(fit['coef'])} features in {fit['iterations']} iterations."
    )
    print(f"Training-only receipt: {destination.relative_to(REPO)}")


if __name__ == "__main__":
    main()
