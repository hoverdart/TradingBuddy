"""Collect or evaluate the registered out-of-sample IEX quote comparison."""

import argparse
from decimal import Decimal
from pathlib import Path

import numpy as np
from check_iex_quote_coverage import ROLES, inspect_window
from check_iex_training_coverage import IEX_ARCHIVE, MINUTE, opening_coverage
from collect_forward_quotes import WINDOWS
from evaluate_forward_huber_quote import comparison, features
from fit_iex_huber_quote import ID as FIT_ID
from fit_iex_huber_quote import registered_frame, selected_price
from rebuild_huber_fit import REPO, SYMBOLS, bound_json, training_path

from tradingbuddy.data.alpaca import Credentials, FetchError, HistoricalClient, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import SnapshotReuse, bar_parameters
from tradingbuddy.data.snapshots import sha256, verify_snapshot
from tradingbuddy.data.validate import validate_bars
from tradingbuddy.research.registration import publish
from tradingbuddy.strategies.mandate import sell_fee

ID = "iex-huber-quote-validation-v1"
ARCHIVE = Path("data/quarantine") / ID
PROTOCOL = Path("research/registrations") / ID / "protocol.md"
PROTOCOL_SHA256 = "58d1392955876c07d627947f3c00df196b1fd2ca21a322dd13495f82f65ddc85"
FIT_SHA256 = "027f5fc407a0cc91f61116f90455c87d93ee7e0df4a3ac7fc93e4f028d9e46a4"
FIRST, LAST = "2026-01-30", "2026-05-29"
BAR_ROLES = ["iex_quote_validation_bars"]


def collect_coverage(root, calendar, client):
    root.mkdir(parents=True, exist_ok=True)
    bar_store = SnapshotReuse(root, resume=True)
    bar_records, bars, eligible = {}, {}, {}
    for symbol in SYMBOLS:
        params = bar_parameters(symbol, "iex", FIRST, LAST)
        key = bar_store.key("bars", params, BAR_ROLES)
        if key not in bar_store.index:
            if client is None:
                raise ValueError(f"IEX validation bars missing for {symbol}")
            bar_store.get(client, "bars", params, roles=BAR_ROLES)
        path = training_path(bar_store.index[key])
        if path.parent != root:
            raise ValueError("Validation snapshot is outside the IEX archive")
        training_path(path / "manifest.json")
        provenance = verify_snapshot(path)
        if provenance["request_parameters"] != params or provenance["adjustment"] != "raw":
            raise ValueError(f"Unexpected validation bar provenance for {symbol}")
        record = {"snapshot": str(path.relative_to(REPO)), "checksum": provenance["checksum"]}
        frame = registered_frame(root, record, symbol=symbol, kind="bars")
        regular = frame.loc[frame.regular_session]
        quality = validate_bars(regular, FIRST, LAST)
        if not quality["quality_pass"] or not regular.adjustment.eq("raw").all():
            raise ValueError(f"Invalid validation bar series for {symbol}")
        available = regular.available_at.le(regular.bar_end) & regular.volume.gt(0)
        opening, prior = opening_coverage(calendar, set(regular.loc[available, "bar_end"]))
        eligible[symbol] = opening & prior
        bar_records[symbol] = record
        bars[symbol] = regular
    quote_root = training_path(root / "quotes")
    quote_root.mkdir(exist_ok=True)
    quote_store = SnapshotReuse(quote_root, resume=True)
    sessions = {}
    for day, timing in calendar.iterrows():
        date = day.date().isoformat()
        full = bool(timing.close - timing.open == 390 * MINUTE)
        absent = [symbol for symbol in SYMBOLS if date not in eligible[symbol]]
        row = {"full_session": full, "missing_bar_inputs": absent, "quotes": {}}
        if full and not absent:
            for role in ROLES:
                offset, length = WINDOWS[role]
                start = timing.open + offset
                row["quotes"][role] = inspect_window(
                    quote_store, start, start + length, role, client
                )
        sessions[date] = row
    return {"bars": bar_records, "sessions": sessions}, bars


def quote_outcomes(root, fit, coverage, bars, calendar):
    vectors = {symbol: features(frame, calendar) for symbol, frame in bars.items()}
    center, scale, coef = map(np.asarray, (fit["center"], fit["scale"], fit["coef"]))
    quote_root = training_path(root / "quotes")
    opportunities, covered = {}, []
    for day, record in coverage["sessions"].items():
        if not record["full_session"] or record["missing_bar_inputs"]:
            continue
        vector = np.asarray(vectors["XLF"][day] + vectors["SPY"][day])
        prediction = float(fit["intercept"] + ((vector - center) / scale) @ coef)
        quotes = record["quotes"]
        missing = [role for role in ROLES if quotes[role]["coverage"]["250"]["status"] != "present"]
        opportunities[day] = {"selected": prediction > 0, "missing_quote_marks": missing}
        if missing:
            continue
        ask = selected_price(quote_root, quotes["entry"], "ask")
        bid = selected_price(quote_root, quotes["exit"], "bid")
        net = {}
        for bps in (2, 5):
            rate = Decimal(bps) / 10000
            sale = bid * (1 - rate)
            net[str(bps)] = sale - ask * (1 + rate) - sell_fee(sale, 1)
        covered.append({"prediction": prediction, "net": net})
    return {"comparison": comparison(covered), "opportunities": opportunities}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fetch", action="store_true", help="Collect and verify coverage only")
    mode.add_argument("--evaluate", action="store_true", help="Run the offline quote comparison")
    args = parser.parse_args()
    try:
        if sha256(training_path(REPO / PROTOCOL)) != PROTOCOL_SHA256:
            raise ValueError("Changed IEX validation protocol")
        root = training_path(REPO / ARCHIVE)
        frozen = bound_json(REPO / IEX_ARCHIVE / f"{FIT_ID}.json", FIT_SHA256)
        if frozen["feed"] != "iex" or frozen["id"] != FIT_ID:
            raise ValueError("An IEX validation requires the registered IEX fit")
        calendar = schedule(FIRST, LAST)
        receipt_path = training_path(root / "coverage.json")
        if args.evaluate and not receipt_path.is_file():
            raise ValueError("Complete the coverage collection before evaluation")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        coverage, bars = collect_coverage(root, calendar, client)
        publish(receipt_path, coverage)
        if args.fetch:
            count = sum(bool(item["quotes"]) for item in coverage["sessions"].values())
            print(f"IEX validation coverage verified for {count} bar-eligible dates")
            return
        result = quote_outcomes(root, frozen["fit"], coverage, bars, calendar)
        publish(
            training_path(root / "result.json"),
            {
                **result,
                "id": ID,
                "protocol_sha256": PROTOCOL_SHA256,
                "fit_sha256": FIT_SHA256,
                "coverage_sha256": sha256(receipt_path),
                "evaluator_sha256": sha256(Path(__file__)),
            },
        )
        summary = result["comparison"]
        print(
            f"IEX validation {summary['gate']}: {summary['selected']} selected dates "
            f"among {summary['covered']} dates with both quotes."
        )
    except (FetchError, MissingCredentials, OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
