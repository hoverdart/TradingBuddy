"""Compare IEX and SIP input coverage on the original Huber training calendar."""

import argparse
import json
from datetime import timedelta
from pathlib import Path

import pandas as pd
from rebuild_huber_fit import (
    ARTIFACTS,
    FIRST_SESSION,
    FIT_SHA256,
    LAST_SESSION,
    REPO,
    SYMBOLS,
    TRAINING,
    bound_json,
    training_path,
)

from tradingbuddy.data.alpaca import Credentials, FetchError, HistoricalClient, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import SnapshotReuse, bar_parameters, read_snapshot
from tradingbuddy.data.snapshots import verify_snapshot
from tradingbuddy.data.validate import validate_bars
from tradingbuddy.research.registration import publish

IEX_ARCHIVE = Path("data/quarantine/iex-huber-training-overlap")
ROLES = ["iex_huber_training_overlap"]
MINUTE = timedelta(minutes=1)


def opening_coverage(calendar, usable):
    openings, prior_closes = set(), set()
    previous_close = None
    for session, timing in calendar.iterrows():
        if timing.close - timing.open == 390 * MINUTE:
            day = session.date().isoformat()
            opening = pd.date_range(timing.open + MINUTE, periods=30, freq="min")
            if set(opening).issubset(usable):
                openings.add(day)
            if previous_close in usable:
                prior_closes.add(day)
        previous_close = timing.close
    return openings, prior_closes


def examine(snapshot, symbol, feed, calendar, expected_checksum=None):
    training_path(snapshot / "manifest.json")
    manifest = verify_snapshot(snapshot)
    provenance = (manifest["symbol"], manifest["feed"], manifest["adjustment"])
    if provenance != (symbol, feed, "raw") or manifest["request_parameters"] != bar_parameters(
        symbol, feed, FIRST_SESSION, LAST_SESSION
    ):
        raise ValueError(f"Unexpected snapshot provenance for {symbol} {feed}")
    if expected_checksum is not None and manifest["checksum"] != expected_checksum:
        raise ValueError(f"Changed registered SIP source for {symbol}")

    frame = read_snapshot(snapshot)
    if not (frame.symbol.eq(symbol) & frame.feed.eq(feed) & frame.adjustment.eq("raw")).all():
        raise ValueError(f"Unexpected data series for {symbol} {feed}")
    regular = frame.loc[frame.regular_session]
    quality = validate_bars(regular, FIRST_SESSION, LAST_SESSION)
    if not quality["quality_pass"]:
        raise ValueError(f"Historical bar quality check failed for {symbol} {feed}")
    available = regular.available_at.le(regular.bar_end) & regular.volume.gt(0)
    openings, prior_closes = opening_coverage(calendar, set(regular.loc[available, "bar_end"]))
    return (
        {
            "snapshot": str(snapshot.relative_to(REPO)),
            "checksum": manifest["checksum"],
            "expected_regular_minutes": quality["expected_minutes"],
            "present_regular_minutes": quality["present_minutes"],
            "complete_regular_sessions": sum(
                day["missing_minutes"] == 0 for day in quality["days"]
            ),
            "complete_openings": len(openings),
            "prior_closes_present": len(prior_closes),
            "opening_and_prior_close_dates": sorted(openings & prior_closes),
        },
        openings & prior_closes,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect missing IEX snapshots")
    args = parser.parse_args()
    try:
        root = training_path(REPO / IEX_ARCHIVE)
        root.mkdir(parents=True, exist_ok=True)
        store = SnapshotReuse(root, resume=True)
        frozen = bound_json(REPO / ARTIFACTS / "fit.json", FIT_SHA256)["training_provenance"]
        reservation = json.loads(training_path(REPO / TRAINING / "reservation.json").read_bytes())
        calendar = schedule(FIRST_SESSION, LAST_SESSION)
        full = calendar.index[calendar.close - calendar.open == 390 * MINUTE]
        report = {
            "first_session_et": FIRST_SESSION,
            "last_session_et": LAST_SESSION,
            "calendar_sessions": len(calendar),
            "full_sessions": len(full),
            "first_in_window_session_supplies_context": FIRST_SESSION,
            "feeds": {},
        }
        for feed in ("sip", "iex"):
            symbols, eligibility = {}, []
            for symbol in SYMBOLS:
                if feed == "sip":
                    snapshot = training_path(REPO / reservation["symbols"][symbol]["path"])
                    if snapshot.parent != REPO / TRAINING:
                        raise ValueError(f"Unexpected SIP training path for {symbol}")
                else:
                    params = bar_parameters(symbol, feed, FIRST_SESSION, LAST_SESSION)
                    key = store.key("bars", params, ROLES)
                    snapshot = store.index.get(key)
                    if snapshot is None:
                        if not args.fetch:
                            raise ValueError(f"Missing IEX snapshot for {symbol}. Use --fetch")
                        client = HistoricalClient(Credentials.from_environment())
                        snapshot = store.get(client, "bars", params, roles=ROLES)
                    snapshot = training_path(snapshot)
                symbols[symbol], eligible = examine(
                    snapshot, symbol, feed, calendar, frozen[symbol] if feed == "sip" else None
                )
                eligibility.append(eligible)
            report["feeds"][feed] = {
                "symbols": symbols,
                "eligible_dates_for_both_symbols": sorted(set.intersection(*eligibility)),
            }
        report_path = root / "coverage.json"
        publish(report_path, report)
    except (FetchError, MissingCredentials, OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    for feed, values in report["feeds"].items():
        eligible = len(values["eligible_dates_for_both_symbols"])
        print(f"{feed.upper()}: {eligible}/{len(full)} full sessions have all required bar inputs")
        for symbol, stats in values["symbols"].items():
            present = stats["present_regular_minutes"]
            expected = stats["expected_regular_minutes"]
            print(f"  {symbol}: {present}/{expected} regular minutes")
    print(f"Coverage receipt: {report_path.relative_to(REPO)}")


if __name__ == "__main__":
    main()
