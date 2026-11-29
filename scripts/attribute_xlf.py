"""Reconcile quote marks and historical accounts for the approved XLF exploration split."""

import argparse
import importlib.util
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import yaml
from evaluate_forward_quote_benchmark import quotes_at

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.replay import _load_approved_bars
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.attribution import TOL, Opportunity, reconcile
from tradingbuddy.research.registration import publish, verify_bindings
from tradingbuddy.research.resting_account import MINUTE, dec, run, visible
from tradingbuddy.strategies.mandate import entry_price_cap

ID = "xlf-attribution-v1"
REG = Path("research/registrations") / ID
ROOT = Path("data")
Q = ROOT / "quarantine/opening-calendar-quote-execution"
D = Decimal


def read(path):
    return json.loads(path.read_bytes())


def adapter(name, manifest, summary):
    if name == "huber":
        score = read(ROOT / "quarantine/earlier-calendar-quote-target/huber_quote_target.json")
        prov = score["provenance"]["exploration"]
        if prov["XLF"] != manifest["checksum"] or prov["quote_sha256"] != sha256(
            Q / "full_comparison.json"
        ):
            raise ValueError("Huber source binding mismatch")
        rows = [r for r in score["exploration"] if r["prediction"] > 0]
        if any(D(r["net"]["5"]) != summary[r["date"]] for r in rows):
            raise ValueError("Huber training-record endpoint differs from quote evidence")
        return {r["date"] for r in rows}
    replay = read(ROOT / "v1-opening-signed-volume-model/replay.json")
    path = ROOT / "v1-opening-signed-volume-model/screen.json"
    if replay["prediction_sha256"] != sha256(path):
        raise ValueError("Signed-volume prediction file changed")
    rows = read(path)["exploration"]["predictions"]
    if any(r["attempt"] != (r["prediction"] > 0) for r in rows):
        raise ValueError("Signed-volume eligibility mismatch")
    return {r["date"] for r in rows if r["attempt"]}


def observed_opportunity(day, timing, bars, rate, record, marks):
    opening = timing.open
    decision = opening + 30 * MINUTE
    history = [visible(bars, opening + n * MINUTE) for n in range(1, 31)]
    stop = cap = None
    if all(r is not None for r in history):
        stop = min(dec(r.low) for r in history)
        cap = entry_price_cap(dec(history[-1].close))
    ask, bid = marks
    entry = exit_low = exit_time = reason = touch_low = None
    if cap is not None and stop < cap:
        reason = "entry_expired"
        for n in range(32, 61):
            at = opening + n * MINUTE
            bar = visible(bars, at)
            if bar is None:
                reason = "missing_entry"
                break
            if dec(bar.low) * (1 + rate) < cap:
                entry, touch_low = at, dec(bar.low)
                break
    if entry is not None:
        latest = timing.close - 7 * MINUTE
        for at in pd.date_range(entry, latest, freq="min"):
            obs = visible(bars, at)
            if obs is None:
                break
            if at > entry and dec(obs.close) <= stop:
                reason = "protective_stop"
            elif at == latest:
                reason = "scheduled"
            else:
                continue
            exit_time = at + 2 * MINUTE
            middle, last = visible(bars, at + MINUTE), visible(bars, exit_time)
            if middle is not None and last is not None:
                exit_low = dec(last.low)
            break
    evidence = {
        "decision_utc": decision.isoformat(),
        "symbol": "XLF",
        "session_et": day,
        "active_from": (opening + 31 * MINUTE).isoformat(),
        "expires": (opening + 60 * MINUTE).isoformat(),
        "observed_entry_ask": ask,
        "observed_exit_bid": bid,
        "quote_snapshot_checksums": record,
        "reference_entry_utc": str(opening + 32 * MINUTE + timedelta(milliseconds=250)),
        "reference_exit_utc": str(timing.close - 5 * MINUTE + timedelta(milliseconds=250)),
        "cap": cap,
        "opening_stop": stop,
        "entry_bar_low": touch_low,
        "inferred_entry": str(entry) if entry is not None else None,
        "unconstrained_exit": str(exit_time) if exit_time is not None else None,
        "unconstrained_exit_low": exit_low,
        "exit_reason": reason,
        "price_basis": "SIP quote marks and bar-inferred account fills",
    }
    return Opportunity(
        day, ask, bid, cap, stop, evidence["inferred_entry"], exit_low, reason, evidence
    )


def historical(name):
    bindings = verify_bindings(Path.cwd(), ID)
    manifest_paths = read(REG / "source-hashes.json")
    for key, value in manifest_paths.items():
        if sha256(Path(key)) != value:
            raise ValueError(f"Changed historical input {key}")
    approval = yaml.safe_load(Path("configs/replay_approval_v1.yaml").read_text())
    path = ROOT / "approved/exploration/XLF-sip-raw"
    if sha256(path / "manifest.json") != approval["snapshot_manifests"]["exploration"]:
        raise ValueError("Unapproved exploration snapshot")
    frame, manifest = _load_approved_bars(path, symbol="XLF", feed="sip")
    bars = frame.loc[frame.regular_session].set_index("bar_end")
    if not bars.index.is_unique:
        raise ValueError("Duplicate minute")
    cal = schedule(**manifest["date_bounds"])
    rate = (D(approval["exploration_spread_bps"]) / 2 + 5) / 10000
    reference = {r["date"]: r for r in read(Q / "post_mark_full.json")["exploration"]["rows"]}
    summary = {
        r["date"]: D(r["display_net_5_bps"])
        for r in read(Q / "full_comparison.json")["exploration"]["rows"]
        if r["delay"] == "250"
    }
    signals = adapter(name, manifest, summary)
    opps = []
    for day in sorted(signals):
        timing = cal.loc[day]
        archived = reference.get(day, {})
        ticks = []
        sources = {}
        for role, at, side in (
            ("entry", timing.open + 32 * MINUTE, 1),
            ("exit", timing.close - 5 * MINUTE, 0),
        ):
            folder = Q / "exploration" / day / (role + "-after")
            checksum, quotes = quotes_at(folder, at)
            if checksum != archived.get(role + "_checksum"):
                raise ValueError(f"Changed {role} quote {day}")
            sources[role] = {"path": str(folder), "checksum": checksum}
            ticks.append(quotes[250][side] if 250 in quotes else None)
        if all(t is not None for t in ticks) and ticks != [
            D(archived["250"]["entry_ask"]),
            D(archived["250"]["exit_bid"]),
        ]:
            raise ValueError("Reference quotes differ from tape")
        opps.append(observed_opportunity(day, timing, bars, rate, sources, ticks))
    frozen = ROOT / "v1-stabilization-opening-range-stop/replay.py"
    spec = importlib.util.spec_from_file_location("historical_account", frozen)
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    signed = original.run(cal, bars, signals, rate)
    account = run(cal, bars, signals, rate)
    if len(signed["events"]) != len(account["events"]):
        raise ValueError("Historical opportunity count differs")
    for old, new in zip(signed["events"], account["events"], strict=True):
        if any(new.get(k) != v for k, v in old.items()):
            raise ValueError(f"Historical event mismatch {old['date']}")
    target = sum((summary[d] for d in signals if d in summary), D(0))
    if name == "huber" and (
        abs(target - D("2.6136")) > D(".00005")
        or abs(signed["net"] + D("10.90")) > D(".005")
        or signed["closed_trades"] != 37
    ):
        raise ValueError("Published Huber endpoint mismatch")
    if name == "signed-volume":
        saved = read(ROOT / "v1-opening-signed-volume-model/replay.json")["splits"]["exploration"][
            "model"
        ]
        if abs(D(saved["net"]) - signed["net"]) > TOL or saved["events"] != signed["events"]:
            raise ValueError("Signed-volume original trace mismatch")
    result = reconcile(name, opps, rate, account, target, signed["net"])
    result.update(
        registration=bindings,
        source_hashes=manifest_paths,
        bar_checksum=manifest["checksum"],
        account_states=account["states"],
        quote_endpoint=target,
        account_endpoint=signed["net"],
    )
    return result


def markdown(result):
    lines = [
        f"# {result['strategy']} exploration attribution",
        "",
        "| Stage | Opportunities | Closes | Net USD | Change USD |",
        "|---|---:|---:|---:|---:|",
    ]
    for s in result["stages"]:
        delta = f"{s['delta']:+.6f}" if s["delta"] is not None else "—"
        lines.append(
            f"| {s['stage']} | {s['opportunities']} | {s['closes']} | {s['total']:+.6f} | {delta} |"
        )
    lines.extend(
        [
            "",
            f"Unexplained residual USD {result['unexplained_residual']:.12f}. "
            f"Unmatched quote records {len(result['unmatched'])}.",
            "",
            "The reference buys at the displayed ask plus 5 bps and sells at the bid less "
            "5 bps, with one sell fee. Cap and exit fills are bar-inferred. Quantity changes "
            "and stage ordering affect subsequent equity. See the registration for conventions.",
            "",
            "| Session | Reference USD | Account USD | Account outcome |",
            "|---|---:|---:|---|",
        ]
    )
    rows = result["rows"]
    reference = {r["session"]: r for r in rows if r["stage"] == "one_share"}
    for r in rows:
        if r["stage"] == "portfolio_risk":
            lines.append(
                f"| {r['session']} | {reference[r['session']]['net']:+.6f} | "
                f"{r['net']:+.6f} | {r['reason']} |"
            )
    lines.extend(
        [
            "",
            "Trace one date in the adjacent JSON using its session key in "
            "`opportunities`, then filter `rows` on the same session. Each row gives "
            "capital, quantity, fees and contribution. The opportunity locates the source "
            "snapshots, observed prices and inferred bar times.",
            "",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=["huber", "signed-volume"])
    name = parser.parse_args().model
    result = historical(name)
    out = ROOT / ID
    publish(out / (name + ".json"), result)
    report = out / (name + ".md")
    body = markdown(result)
    if report.exists() and report.read_text() != body:
        raise ValueError("Existing report differs")
    if not report.exists():
        report.write_text(body)
    print("\n".join(body.splitlines()[:13]))
