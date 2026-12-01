"""Reproduce the registered historical Huber fit from its original training inputs."""

import argparse
import json
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import numpy as np
from evaluate_forward_huber_quote import ARTIFACTS, FIT_SHA256, features

from tradingbuddy.data.access import _check, load_collection
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import verify_snapshot
from tradingbuddy.strategies.mandate import sell_fee

REPO = Path(__file__).resolve().parents[1]
TRAINING = Path("data/quarantine/earlier-research-20220930-20240929")
QUOTES = Path("data/quarantine/earlier-calendar-quote-target/earlier_quotes.json")
SYMBOLS = ("XLF", "SPY")
FIRST_SESSION = "2022-09-30"
LAST_SESSION = "2024-09-27"


def training_path(path: Path) -> Path:
    if _check(path, collection=True) != path:
        raise ValueError(f"Unexpected symlink at {path}")
    return path


def bound_json(path: Path, expected: str) -> dict | list:
    raw = training_path(path).read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"Changed training input: {path}")
    return json.loads(raw)


def load_training(repo: Path, provenance: dict) -> tuple[list[str], np.ndarray, np.ndarray]:
    calendar = schedule(FIRST_SESSION, LAST_SESSION)
    full = calendar[calendar.close - calendar.open == timedelta(minutes=390)]
    rows = bound_json(repo / QUOTES, provenance["quote_sha256"])
    if [row["date"] for row in rows] != full.index.strftime("%Y-%m-%d").tolist():
        raise ValueError("Training quote dates differ from the registered full-session calendar")
    reservation = json.loads(training_path(repo / TRAINING / "reservation.json").read_bytes())
    vectors = {}
    for symbol in SYMBOLS:
        snapshot = training_path(repo / reservation["symbols"][symbol]["path"])
        if snapshot.parent != repo / TRAINING:
            raise ValueError(f"Unexpected historical snapshot path for {symbol}")
        training_path(snapshot / "manifest.json")
        manifest = verify_snapshot(snapshot)
        if (
            manifest["symbol"],
            manifest["feed"],
            manifest["adjustment"],
            manifest["checksum"],
        ) != (symbol, "sip", "raw", provenance[symbol]):
            raise ValueError(f"Training snapshot provenance mismatch for {symbol}")
        frame = load_collection(snapshot / "normalized")
        if len(frame) != manifest["record_count"]:
            raise ValueError(f"Training snapshot row count mismatch for {symbol}")
        vectors[symbol] = features(frame.loc[frame.regular_session], calendar)

    days, inputs, targets = [], [], []
    cost = Decimal("0.0002")
    for row in rows:
        day = row["date"]
        if "250" not in row or any(day not in vectors[symbol] for symbol in SYMBOLS):
            continue
        tick = row["250"]
        ask, bid = Decimal(tick["entry_ask"]), Decimal(tick["exit_bid"])
        if bid - ask - sell_fee(bid, 1) != Decimal(tick["net"]):
            raise ValueError(f"Original training quote label failed to reconcile for {day}")
        sale = bid * (1 - cost)
        targets.append(float(sale - ask * (1 + cost) - sell_fee(sale, 1)))
        days.append(day)
        inputs.append(vectors["XLF"][day] + vectors["SPY"][day])
    return days, np.asarray(inputs), np.asarray(targets)


def fit_huber(days: list[str], inputs: np.ndarray, targets: np.ndarray) -> dict:
    center, scale = inputs.mean(axis=0), inputs.std(axis=0)
    scale[scale == 0] = 1
    z = (inputs - center) / scale
    intercept = float(targets.mean())
    ridge = 10
    coef = np.linalg.solve(z.T @ z + ridge * np.eye(z.shape[1]), z.T @ (targets - intercept))
    residual = targets - (intercept + z @ coef)
    transition = 1.345 * 1.4826 * np.median(np.abs(residual - np.median(residual)))
    if not transition > 0:
        raise ValueError("Invalid Huber transition")

    design = np.column_stack((np.ones(len(z)), z))
    penalty = np.diag([0] + [ridge] * z.shape[1])
    parameters = np.r_[intercept, coef]
    for iteration in range(1, 1001):
        errors = np.abs(targets - design @ parameters)
        weights = np.divide(transition, errors, out=np.ones_like(errors), where=errors > transition)
        updated = np.linalg.solve(
            design.T @ (design * weights[:, None]) + penalty, design.T @ (weights * targets)
        )
        if np.max(np.abs(updated - parameters)) < 1e-10:
            return {
                "dates": len(days),
                "first_date": days[0],
                "last_date": days[-1],
                "iterations": iteration,
                "transition": float(transition),
                "center": center.tolist(),
                "scale": scale.tolist(),
                "intercept": float(updated[0]),
                "coef": updated[1:].tolist(),
            }
        parameters = updated
    raise ValueError("Huber fit did not converge")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        frozen = bound_json(REPO / ARTIFACTS / "fit.json", FIT_SHA256)
        days, inputs, targets = load_training(REPO, frozen["training_provenance"])
        if inputs.shape != (frozen["fit"]["dates"], len(frozen["fit"]["coef"])):
            raise ValueError("Unexpected number of training examples or features")
        rebuilt = fit_huber(days, inputs, targets)
        changed = [key for key, value in rebuilt.items() if value != frozen["fit"][key]]
        if changed:
            raise ValueError(f"Rebuilt fit differs from the registered numeric values: {changed}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(
        f"Rebuilt the registered Huber fit exactly from {len(days)} examples "
        f"and {inputs.shape[1]} features in {rebuilt['iterations']} iterations."
    )


if __name__ == "__main__":
    main()
