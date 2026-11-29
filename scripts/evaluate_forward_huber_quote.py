"""Evaluate the frozen Huber model only after the calendar-forward quote window."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
from evaluate_forward_quote_benchmark import BAR_ARCHIVE
from evaluate_forward_quote_benchmark import RESULT as BENCHMARK

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters, read_snapshot
from tradingbuddy.data.snapshots import verify_snapshot, write_json

ARTIFACTS = Path("data/v1-forward-huber-quote")
FIT_SHA256 = "ef1114d83db9c32e395bf9beec81690fc3912a6ab8f9481d008f4136a15374f5"
minutes = timedelta(minutes=1)


def features(frame, cal):
    indexed = frame.set_index("bar_end")
    assert indexed.index.is_unique
    previous = None
    rows = {}
    for session, timing in cal.iterrows():
        start, end = timing["open"], timing["close"]
        prior, previous = previous, None
        if end in indexed.index:
            last = indexed.loc[end]
            if last.volume > 0 and last.available_at <= end:
                previous = float(last.close)
        stamps = pd.date_range(start + minutes, periods=30, freq="1min")
        if prior is None or end - start != 390 * minutes or not stamps.isin(indexed.index).all():
            continue
        window = indexed.loc[stamps]
        if not (window.available_at.le(window.index).all() and window.volume.gt(0).all()):
            continue
        opening = float(window.open.iloc[0])
        close = float(window.close.iloc[-1])
        high, low = float(window.high.max()), float(window.low.min())
        vwap = float(
            ((window.high + window.low + window.close) * window.volume).sum()
            / (3 * window.volume.sum())
        )
        rows[str(session.date())] = (
            opening / prior - 1,
            close / opening - 1,
            (high - low) / opening,
            close / vwap - 1,
            (close - low) / (high - low) if high > low else 0.5,
        )
    return rows


def daily_features(root, calendar):
    vectors = {}
    checksums = {}
    for symbol in ("XLF", "SPY"):
        pieces = []
        checksums[symbol] = {}
        for session in calendar.index:
            day = session.date().isoformat()
            directory = root / BAR_ARCHIVE / day / symbol
            record = json.loads((directory / "snapshot.json").read_text())
            path = root / record["path"]
            if path.resolve().parent != directory.resolve():
                raise ValueError(f"Unexpected bar path for {day} {symbol}")
            manifest = verify_snapshot(path)
            if manifest["checksum"] != record["checksum"] or manifest[
                "request_parameters"
            ] != bar_parameters(symbol, "sip", day, day):
                raise ValueError(f"Unexpected bar provenance for {day} {symbol}")
            frame = read_snapshot(path)
            pieces.append(frame.loc[frame.regular_session])
            checksums[symbol][day] = manifest["checksum"]
        vectors[symbol] = features(pd.concat(pieces, ignore_index=True), calendar)
    return vectors, checksums


def comparison(rows):
    selected = [row for row in rows if row["prediction"] > 0]
    metrics = {}
    for bps in ("2", "5"):
        net = sum((row["net"][bps] for row in selected), Decimal(0))
        control = sum((row["net"][bps] for row in rows), Decimal(0))
        metrics[bps] = {
            "selected_net": net,
            "selected_mean": net / len(selected) if selected else None,
            "control_net": control,
            "control_mean": control / len(rows) if rows else None,
        }
    if len(selected) < 20:
        gate = "inconclusive"
    elif all(
        values["selected_net"] > 0 and values["selected_mean"] > values["control_mean"]
        for values in metrics.values()
    ):
        gate = "passed"
    else:
        gate = "failed"
    return {
        "cash_net": "0",
        "selected": len(selected),
        "covered": len(rows),
        "gate": gate,
        "costs": metrics,
    }


def evaluate(root, now):
    calendar = schedule("2026-11-30", "2027-06-01")
    if len(calendar) != 126:
        raise ValueError("Forward calendar no longer matches the registration")
    if now < calendar.close.iloc[-1] + 20 * minutes:
        print("Waiting for the registered Huber quote window to complete")
        return
    path = root / BENCHMARK
    if not path.is_file():
        print("Waiting for the completed forward quote benchmark")
        return
    frozen = (root / ARTIFACTS / "fit.json").read_bytes()
    if hashlib.sha256(frozen).hexdigest() != FIT_SHA256:
        raise ValueError("Registered Huber fit checksum mismatch")
    fit = json.loads(frozen)["fit"]
    benchmark = path.read_bytes()
    outcome = json.loads(benchmark)
    full = calendar[calendar.close - calendar.open == 390 * minutes]
    dates = [day.date().isoformat() for day in full.index]
    if outcome["full_dates"] != len(dates) or [row["date"] for row in outcome["dates"]] != dates:
        raise ValueError("Forward benchmark calendar mismatch")

    vectors, hashes = daily_features(root, calendar)
    center, scale, coef = map(np.asarray, (fit["center"], fit["scale"], fit["coef"]))
    rows = []
    excluded = {}
    for quote in outcome["dates"]:
        day = quote["date"]
        if hashes["XLF"][day] != quote["bar_checksum"]:
            raise ValueError(f"Benchmark bar checksum mismatch on {day}")
        mark = quote["comparisons"].get("250")
        reasons = [
            f"{symbol}_features_unavailable"
            for symbol in ("XLF", "SPY")
            if day not in vectors[symbol]
        ]
        if mark is None:
            reasons.append("quote_250ms_unavailable")
        if reasons:
            excluded[day] = reasons
            continue
        vector = np.asarray(vectors["XLF"][day] + vectors["SPY"][day])
        forecast = float(fit["intercept"] + ((vector - center) / scale) @ coef)
        rows.append(
            {
                "date": day,
                "prediction": forecast,
                "net": {bps: Decimal(mark[f"display_net_{bps}_bps"]) for bps in ("2", "5")},
            }
        )
    payload = json.loads(
        json.dumps(
            {
                "fit_sha256": FIT_SHA256,
                "benchmark_sha256": hashlib.sha256(benchmark).hexdigest(),
                "bar_checksums": hashes,
                "coverage": {
                    "full_sessions": len(dates),
                    "shortened_sessions": [
                        day.date().isoformat() for day in calendar.index.difference(full.index)
                    ],
                    "excluded_full_sessions": excluded,
                },
                "summary": comparison(rows),
                "rows": rows,
            },
            default=str,
        )
    )
    destination = root / ARTIFACTS / "result.json"
    if destination.exists():
        if json.loads(destination.read_text()) != payload:
            raise ValueError("Existing Huber quote report differs from this evaluation")
    else:
        write_json(destination, payload)
    print(json.dumps(payload["summary"]))


if __name__ == "__main__":
    evaluate(Path.cwd(), datetime.now(UTC))
