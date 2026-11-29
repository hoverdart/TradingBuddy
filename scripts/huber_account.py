"""Publish the independent account replay after its last exchange close + 20 min."""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
from check_forward_coverage import ARCHIVE, DEFAULT_ROOT
from collect_huber_active import tape_evidence
from evaluate_forward_huber_quote import FIT_SHA256, features

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters, read_snapshot
from tradingbuddy.data.snapshots import sha256, verify_snapshot
from tradingbuddy.research.registration import publish, verify_bindings
from tradingbuddy.research.resting_account import MINUTE, run
from tradingbuddy.strategies.mandate import sell_fee

REPO = Path(__file__).resolve().parents[1]
ID = "huber-account-v1"


def verdict(model, control, missing):
    if model["terminal"]:
        return "failed_risk"
    if missing or control["terminal"] == "unresolved_exit" or control["net_per_trade"] is None:
        return "inconclusive_missing_evidence"
    if model["closed_trades"] < 20:
        return "inconclusive_insufficient_closes"
    if model["net"] > 0 and model["net_per_trade"] > control["net_per_trade"]:
        return "passed"
    return "failed_performance"


def reconcile_cash(arm):
    """Independently post the event record and check every end-of-session balance."""
    cash = Decimal(1000)
    pending = {}
    held = 0
    events = {event["date"]: event for event in arm["events"]}
    if len(events) != len(arm["events"]):
        raise ValueError("Duplicate daily account event")
    for state in arm["states"]:
        day = state["date"]
        for due in [due for due in pending if due <= day]:
            cash += pending.pop(due)
        event = events.get(day, {})
        if "entry_fill" in event:
            if held:
                raise ValueError("Entry while invested")
            held = event["shares"]
            cash -= held * Decimal(event["cap"])
        if "exit_fill" in event:
            sale, fees = Decimal(event["sale"]), Decimal(event["fees"])
            if not held or fees != sell_fee(sale, held) or event["settles_on"] <= day:
                raise ValueError("Invalid fee or settlement")
            expected_net = held * (sale - Decimal(event["cap"])) - fees
            if abs(expected_net - Decimal(event["net"])) > Decimal("1e-20"):
                raise ValueError("Trade net differs from its fills")
            pending[event["settles_on"]] = sale * held - fees
            held = 0
        credit = sum(pending.values(), Decimal(0))
        if (
            held != state["shares"]
            or abs(cash - state["settled"]) > Decimal("1e-20")
            or abs(credit - state["unsettled"]) > Decimal("1e-20")
            or ((state["equity"] is None) != bool(held))
            or (not held and abs(cash + credit - state["equity"]) > Decimal("1e-20"))
        ):
            raise ValueError(f"Daily account state differs from its fills on {day}")
    if arm["ending_equity"] != arm["states"][-1]["equity"]:
        raise ValueError("Terminal equity mismatch")


def load_bars(root, cal):
    frames, hashes, missing = {}, {}, []
    for symbol in ("XLF", "SPY"):
        parts = []
        for session, timing in cal.iterrows():
            day = str(session.date())
            folder = root / ARCHIVE / day / symbol
            marker = folder / "snapshot.json"
            if not marker.exists():
                missing.append([day, symbol, "no snapshot"])
                continue
            record = json.loads(marker.read_bytes())
            path = root / record["path"]
            if path.resolve().parent != folder.resolve():
                raise ValueError("Unexpected snapshot path")
            manifest = verify_snapshot(path)
            if manifest["checksum"] != record["checksum"] or manifest[
                "request_parameters"
            ] != bar_parameters(symbol, "sip", day, day):
                raise ValueError(f"Changed snapshot {day} {symbol}")
            frame = read_snapshot(path).query("regular_session").sort_values("bar_end")
            expected = pd.date_range(timing.open, timing.close, freq="min", inclusive="right")
            if (
                not frame.empty
                and not (
                    frame.symbol.eq(symbol)
                    & frame.feed.eq("sip")
                    & frame.adjustment.eq("raw")
                    & frame.session_date.eq(day)
                    & frame.bar_end.isin(expected)
                ).all()
            ):
                raise ValueError("Mixed archive")
            if frame.bar_end.duplicated().any():
                raise ValueError("Ambiguous minute")
            if (
                not pd.DatetimeIndex(frame.bar_end).equals(expected)
                or not (frame.available_at.le(frame.bar_end) & frame.volume.gt(0)).all()
            ):
                missing.append([day, symbol, "missing or unusable minute"])
            hashes[f"{day}/{symbol}"] = [record["path"], manifest["checksum"], sha256(marker)]
            parts.append(frame)
        frames[symbol] = (
            pd.concat(parts)
            if parts
            else pd.DataFrame(columns=["bar_end", "volume", "available_at", "close", "low"])
        )
    return frames, hashes, missing


def evaluate(root, now):
    registration = verify_bindings(REPO, ID)
    directory = REPO / "research/registrations" / ID
    cfg = json.loads((directory / "config.json").read_bytes())
    cal = schedule(cfg["start"], cfg["end"])
    if len(cal) != cfg["sessions"]:
        raise ValueError("Calendar changed")
    fit_path = root / "data/v1-forward-huber-quote/fit.json"
    if sha256(fit_path) != FIT_SHA256 or cfg["fit_sha256"] != FIT_SHA256:
        raise ValueError("Changed Huber fit")
    if now < cal.close.iloc[-1] + 20 * MINUTE:
        print("Pending final session and close buffer")
        return
    frames, hashes, missing = load_bars(root, cal)
    fit = json.loads(fit_path.read_bytes())["fit"]
    vectors = [features(frames[s], cal) for s in ("XLF", "SPY")]
    rows = {}
    for day in sorted(vectors[0].keys() & vectors[1].keys()):
        vector = np.array(vectors[0][day] + vectors[1][day])
        pred = float(fit["intercept"] + ((vector - fit["center"]) / fit["scale"]) @ fit["coef"])
        rows[day] = {"features": vector.tolist(), "prediction": pred}
    scenarios = {}
    for bps in [cfg["primary_bps"], cfg["secondary_bps"]]:
        rate = (Decimal(cfg["spread_bps"]) / 2 + bps) / 10000
        arms = {
            arm: run(cal, frames["XLF"].set_index("bar_end"), days, rate)
            for arm, days in {
                "huber": {d for d, r in rows.items() if r["prediction"] > 0},
                "unconditional": set(rows),
                "cash": set(),
            }.items()
        }
        for arm in arms.values():
            reconcile_cash(arm)
            for event in arm["events"]:
                if "active_from" in event:
                    event["observed_tape"] = tape_evidence(
                        root,
                        event["date"],
                        pd.Timestamp(event["active_from"]),
                        pd.Timestamp(event["expires"]),
                        Decimal(event["cap"]),
                        filled_at=pd.Timestamp(event["entry_fill"])
                        if "entry_fill" in event
                        else None,
                    )
            arm["attempt_counts"] = {
                "policy_selected": sum(s["selected"] for s in arm["states"]),
                "orders": sum("active_from" in e for e in arm["events"]),
                "expired": sum(e["reason"] == "entry_expired" for e in arm["events"]),
                "closed": arm["closed_trades"],
            }
        model = arms["huber"]
        arms["equity_difference"] = {
            key: model["net"] - arms[key]["net"]
            if model["net"] is not None and arms[key]["net"] is not None
            else None
            for key in ("unconditional", "cash")
        }
        scenarios[str(bps)] = arms
    primary = scenarios[str(cfg["primary_bps"])]
    payload = {
        "registration": registration,
        "fit": FIT_SHA256,
        "inputs": hashes,
        "missing": missing,
        "signals": rows,
        "calendar": [
            {
                "session": str(session.date()),
                "open_utc": timing.open.isoformat(),
                "close_utc": timing.close.isoformat(),
                "eligible": str(session.date()) in rows,
                "excluded": (
                    ["warmup"]
                    if session == cal.index[0]
                    else ["short_session"]
                    if timing.close - timing.open != 390 * MINUTE
                    else [
                        f"{symbol}_features_unavailable"
                        for symbol, vector in zip(("XLF", "SPY"), vectors, strict=True)
                        if str(session.date()) not in vector
                    ]
                ),
            }
            for session, timing in cal.iterrows()
        ],
        "scenarios": scenarios,
        "verdict": verdict(primary["huber"], primary["unconditional"], missing),
    }
    publish(root / "data" / ID / "result.json", payload)
    print(payload["verdict"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    evaluate(parser.parse_args().root, datetime.now(UTC))
