"""Audit eligible inputs, freeze development weights and publish each split once."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from collect_monthly_trend import BASE, CFG, SYMBOLS, load, requests_for

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.monthly import Market, decisions, paired_blocks, simulate
from tradingbuddy.research.registration import publish, verify_bindings

OUT = BASE.parent
REPO = Path(__file__).resolve().parents[1]


def market_data(split):
    start = CFG["start"] if split != "prospective" else "2025-12-01"
    end = CFG["development" if split == "development" else split][1]
    cal = schedule(start, end)
    dates = cal.index.tz_localize(None)
    close = pd.DataFrame(index=dates, columns=SYMBOLS, dtype=float)
    sizing, fills = close.copy(), close.copy()
    dividends, splits = close.fillna(0), close.fillna(1)
    payments, rates, hashes, issues = {}, {}, {}, []
    ids = set()
    for part in ["development", "reserved"] if split == "reserved" else [split]:
        for name, source, params in requests_for(part):
            key = part + "/" + name
            path = BASE / (key + ".json")
            if not path.is_file():
                issues.append(f"Absent request {key}")
                continue
            hashes[key] = sha256(path)
            for page in load(key, params, source):
                if source == "effr":
                    for r in page["refRates"]:
                        if r["type"] != "EFFR" or r["revisionIndicator"]:
                            issues.append(f"Rate type or revision {r['effectiveDate']}")
                        rates[pd.Timestamp(r["effectiveDate"])] = float(r["percentRate"])
                elif source == "bars":
                    for sym, rows in (page["bars"] or {}).items():
                        if sym not in params["symbols"].split(","):
                            raise ValueError("Unexpected symbol")
                        for r in rows:
                            t = pd.Timestamp(r["t"])
                            day = pd.Timestamp(t.tz_convert("America/New_York").date())
                            if day not in close.index or r["v"] <= 0:
                                raise ValueError("Invalid session or volume")
                            if params["timeframe"] == "1Day":
                                dest, val = close, r["c"]
                            elif t == pd.Timestamp(params["start"]):
                                dest, val = sizing, r["c"]
                            elif t == pd.Timestamp(params["end"]):
                                dest, val = fills, r["o"]
                            else:
                                continue
                            if pd.notna(dest.at[day, sym]) or not np.isfinite(val) or val <= 0:
                                raise ValueError("Duplicate or invalid price")
                            dest.at[day, sym] = val
                else:
                    for kind, rows in (page["corporate_actions"] or {}).items():
                        for r in rows:
                            sym = r["symbol"]
                            if sym != params["symbols"] or r["id"] in ids:
                                raise ValueError("Ambiguous corporate action")
                            ids.add(r["id"])
                            day = pd.Timestamp(r.get("ex_date"))
                            if day not in dates:
                                issues.append(f"Undated or outside session action {r['id']}")
                                continue
                            processed = pd.Timestamp(r.get("process_date"))
                            if pd.isna(processed) or processed > day:
                                issues.append(f"Action unavailable on ex-date {sym} {day.date()}")
                            if kind in ("forward_splits", "reverse_splits"):
                                splits.at[day, sym] *= float(r["new_rate"]) / float(r["old_rate"])
                            elif kind == "cash_dividends":
                                dividends.at[day, sym] += float(r["rate"])
                                pay = r.get("payable_date") or r.get("pay_date")
                                if not pay or pd.Timestamp(pay) < day:
                                    issues.append(f"Missing/invalid payment {sym} {day.date()}")
                                else:
                                    payments[day, sym] = pd.Timestamp(pay)
                            else:
                                issues.append(f"Unsupported corporate action {kind}")
    for symbol in SYMBOLS:
        for day in dates[close[symbol].isna()]:
            issues.append(f"Missing daily bar {symbol} {day.date()}")
    firsts = pd.Series(dates, index=dates.to_period("M")).groupby(level=0).first()
    for day in firsts[firsts >= pd.Timestamp(CFG["development"][0])]:
        for symbol in SYMBOLS:
            for label, frame in (("09:30", sizing), ("09:32", fills)):
                if pd.isna(frame.at[day, symbol]):
                    issues.append(f"Missing {label} bar {symbol} {day.date()}")
    for period, group in dividends.groupby(dates.to_period("Q")):
        if group.SPY.sum() == 0 and len(group) > 45:
            issues.append(f"Missing SPY distribution {period}")
    for year, group in dividends.groupby(dates.year):
        if len(group) > 245 and (group.IEF > 0).sum() < 10:
            issues.append(f"Sparse IEF distributions {year}")
    rates = pd.Series(rates, dtype=float).sort_index()
    cash_factor = pd.Series(1.0, index=dates)
    for earlier, later in zip(dates[:-1], dates[1:], strict=True):
        pos = rates.index.searchsorted(earlier) - 1 if len(rates) else -1
        if pos < 0 or (earlier - rates.index[pos]).days > 7:
            issues.append(f"Cash fixing unavailable {earlier.date()}")
        else:
            cash_factor.at[later] += rates.iloc[pos] / 100 * (later - earlier).days / 360
    return Market(close, sizing, fills, cash_factor, splits, dividends, payments), hashes, issues


def evaluate(split):
    reg = verify_bindings(REPO, CFG["id"])
    if split == "prospective" and datetime.now(UTC) < pd.Timestamp("2030-01-01", tz="UTC"):
        raise ValueError("Future confirmation pending")
    weights_file = OUT / "development-weights.json"
    if split != "development" and not weights_file.exists():
        raise ValueError("Development exposure weights unavailable; reserved inputs remain sealed")
    if split != "development":
        dev = json.loads((OUT / "development-results.json").read_bytes())
        if sha256(weights_file) != dev["weights_hash"]:
            raise ValueError("Frozen development weights changed")
        # Verify calibration inputs before opening any reserved price record.
        for name, digest in dev["inputs"].items():
            if sha256(BASE / (name + ".json")) != digest:
                raise ValueError(f"Changed development input {name}")
        completed = OUT / (split + "-results.json")
        if completed.exists():
            saved = json.loads(completed.read_bytes())
            manifest = json.loads((OUT / (split + "-manifest.json")).read_bytes())
            if (
                manifest["registration"] != reg
                or manifest["hashes"] != saved["inputs"]
                or saved["weights_hash"] != dev["weights_hash"]
            ):
                raise ValueError("Changed final publication bindings")
            for name, digest in saved["inputs"].items():
                if sha256(BASE / (name + ".json")) != digest:
                    raise ValueError(f"Changed reserved input {name}")
            print(split, saved["decision"])
            return
    market, hashes, issues = market_data(split)
    publish(
        OUT / (split + ("-final-eligibility.json" if split == "development" else "-manifest.json")),
        {"hashes": hashes, "registration": reg, "issues": issues},
    )
    if issues:
        print(
            "Inconclusive:",
            len(issues),
            "input defects",
            dict(Counter(x.split()[0] for x in issues)),
        )
        return
    start, end = CFG[split]
    scores = decisions(market)
    targets = (scores > 1).astype(float).mask(scores.isna()) / 4
    weights = json.loads(weights_file.read_bytes())["weights"] if split != "development" else None
    results = {}
    for bps in [CFG["primary_bps"], CFG["adverse_bps"]]:

        def arm(target, cost=bps):
            return simulate(market, start, end, target, cost, CFG["initial_usd"])

        timing = arm(targets)
        if weights is None:
            weights = timing["mean_weights"]
            publish(weights_file, {"weights": weights, "inputs": hashes, "registration": reg})
        base = targets.copy()
        base.loc[:, :] = weights
        matched = arm(base)
        results[str(bps)] = {
            "timing": timing,
            "matched": matched,
            "invested": arm(base * 0 + 0.25),
            "cash": arm(base * 0),
            "advantage": timing["annualized"] - matched["annualized"],
            "exposure_difference": (
                np.array(timing["mean_weights"]) - matched["mean_weights"]
            ).tolist(),
            "paired_interval": paired_blocks(
                timing, matched, CFG["initial_usd"], CFG["seed"], CFG["block_months"]
            ),
        }
    primary, adverse = results[str(CFG["primary_bps"])], results[str(CFG["adverse_bps"])]
    decision = (
        "reject"
        if primary["advantage"] <= 0
        else (
            "merits further prospective observation"
            if primary["paired_interval"][0] > 0 and adverse["advantage"] > 0
            else "inconclusive"
        )
    )
    publish(
        OUT / (split + "-results.json"),
        {
            "decision": decision,
            "scenarios": results,
            "weights_hash": sha256(weights_file),
            "inputs": hashes,
        },
    )
    print(split, decision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["development", "reserved", "prospective"])
    evaluate(parser.parse_args().split)
