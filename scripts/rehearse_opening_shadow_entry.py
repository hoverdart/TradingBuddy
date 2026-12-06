"""Exercise the opening-range proposal and risk gate with a synthetic market feed."""

import argparse
import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report
from public_http_receipt import now_utc

from buddycore.accounting import CashAccount
from buddycore.clock import ReplayClock
from buddycore.contracts import Bar, Decision, MarketObservation, RiskResult
from buddycore.halt import HaltJournal, HealthSample
from buddycore.risk import size_entry
from tradingbuddy.config import parse_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.features import MINUTE, visible_minutes
from tradingbuddy.strategies.entry_rule_trace import EntryRuleTrace
from tradingbuddy.strategies.mandate import entry_price_cap
from tradingbuddy.strategies.replay_sizing import (
    mandate_entry_limits,
    replay_entry_request,
    replay_entry_stop,
)

SCOPE = "opening_h1_shadow_entry_rehearsal_v1"
ARCHIVE = Path("data/quarantine/opening-h1-shadow-entry-rehearsals-v1")
SESSION = date(2026, 12, 7)
SYMBOL = "XLF"
FEED = "synthetic_h1_rehearsal"
FIXTURE_MAX_AGE = timedelta(seconds=2)


def approved_config(repo):
    approval = parse_config(checked(repo / "configs/replay_approval_v1.yaml").read_bytes())
    config, digests = {}, {}
    for name in ("experiment", "risk"):
        raw = checked(repo / f"configs/{name}_v0.yaml").read_bytes()
        digest = sha256(raw).hexdigest()
        body = parse_config(raw)
        if digest != approval[f"{name}_sha256"] or body["live_enabled"] is not False:
            raise ValueError(f"Shadow rehearsal requires the approved disabled {name} config")
        config[name], digests[name] = body, digest
    return config, digests


def fixture(opening, *, signal_delay=timedelta(0), signal_low="100.30"):
    bars = []
    for offset in range(31):
        start = opening + offset * MINUTE
        end = start + MINUTE
        signal = offset == 30
        received = end + signal_delay if signal else end
        fields = (
            {"open": "100.30", "high": "100.65", "low": signal_low, "close": "100.50"}
            if signal
            else {"open": "100.10", "high": "100.30", "low": "100.00", "close": "100.20"}
        )
        bars.append(
            MarketObservation(
                event_time=start,
                available_at=received,
                session_date=SESSION,
                instrument_id=SYMBOL,
                symbol=SYMBOL,
                feed=FEED,
                exchange_timestamp=start,
                received_time=received,
                retrieval_time=received,
                availability_basis="observed_receipt",
                vendor_response_hash=sha256(f"{SCOPE}:{offset}:{fields}".encode()).hexdigest(),
                adjustment="raw",
                bar=Bar(start=start, end=end, volume=100, **fields),
            )
        )
    return bars


def check_entry(journal, observations, *, timing, cutoff, config, digests, connected=True):
    opening, closing = timing.open.to_pydatetime(), timing.close.to_pydatetime()
    if any(item.feed != FEED or item.symbol != SYMBOL for item in observations):
        raise ValueError("The shadow entry rehearsal requires the synthetic XLF fixture feed")
    visible = ReplayClock(observations).visible_bars(cutoff)
    minutes = visible_minutes(visible, as_of=cutoff, session_open=opening)
    trace = EntryRuleTrace()
    stop = replay_entry_stop(
        "strategy",
        "H1",
        minutes,
        opening=opening,
        closing=closing,
        cutoff=cutoff,
        trace=trace,
    )
    account = CashAccount(session_date=SESSION, settled_cash=config["experiment"]["initial_cash"])
    request, sizing, blockers = None, None, ()
    if stop is not None:
        cap = entry_price_cap(minutes[cutoff - MINUTE].close)
        request = replay_entry_request(account, cap, stop)
        sizing = size_entry(account, request, mandate_entry_limits(account.settled_cash))
        if sizing.shares == 0:
            blockers = (f"entry_sizing_{sizing.reason}",)
    if SYMBOL not in config["risk"]["symbol_allowlist"]:
        blockers += ("symbol_not_allowed",)

    identifier = f"{journal.run_id}:{cutoff.isoformat()}"
    data = [item.model_dump(mode="json") for item in visible]
    decision = Decision(
        event_time=cutoff,
        available_at=cutoff,
        session_date=SESSION,
        decision_id=identifier,
        as_of=cutoff,
        run_id=journal.run_id,
        strategy_version="minute-mandate-v1",
        code_version=sha256(Path(__file__).read_bytes()).hexdigest(),
        config_version=digests["experiment"],
        visible_data_cutoff=cutoff,
        visible_data_hash=sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
        features={key: str(value) for key, value in trace.values.items()},
        hypothesis_id="H1",
        proposed_side="buy" if request else "none",
        proposed_notional=request.entry_price * request.shares if request else None,
        proposed_limit=request.entry_price if request else None,
        proposed_expiry=None,
        no_trade_reason=None if request else trace.reason,
    )
    source = {
        "decision": decision.model_dump(mode="json"),
        "visible_bars": len(visible),
        "signal_reason": trace.reason,
        "synthetic_feed": FEED,
        "entry_request": request.model_dump(mode="json") if request else None,
        "entry_sizing": sizing.model_dump(mode="json") if sizing else None,
    }
    latest = visible[-1] if visible else None
    readiness = journal.check(
        identifier,
        HealthSample(
            cutoff,
            connected,
            latest.bar.end if latest else None,
            latest.available_at if latest else None,
            cutoff if connected else None,
        ),
        max_data_age=FIXTURE_MAX_AGE,
        max_heartbeat_age=FIXTURE_MAX_AGE,
        session_blocker=decision.no_trade_reason,
        account_blockers=blockers,
        source_evidence=source,
    )
    attempts = journal.audit(identifier)
    last = attempts[-1]
    if last.source_evidence != source or readiness.reasons != last.reasons:
        raise ValueError("Shadow entry did not commit its complete decision and risk evidence")
    shares = sizing.shares if readiness.allowed and sizing else 0
    outcome = "denied" if not shares else sizing.reason
    risk = RiskResult(
        event_time=cutoff,
        available_at=cutoff,
        session_date=SESSION,
        risk_id=f"{identifier}:{last.sequence}",
        decision_id=identifier,
        policy_version=digests["risk"],
        checks={"fixture_entry_gate": readiness.allowed},
        values={"hypothetical_permitted_shares": shares},
        outcome="allowed" if outcome == "approved" else outcome,
        broker_cash_exposure_snapshot={
            "basis": "synthetic_cash",
            "settled_cash": str(account.settled_cash),
        },
        reason=", ".join(readiness.reasons) if not shares else sizing.reason,
    )
    return {**source, "risk": risk.model_dump(mode="json"), "journal_outcome": last.outcome}


def rehearse(folder, repo):
    config, digests = approved_config(repo)
    timing = schedule(SESSION.isoformat(), SESSION.isoformat()).iloc[0]
    opening = timing.open.to_pydatetime()
    nominal, signal = opening + 30 * MINUTE, opening + 31 * MINUTE
    cases = {}

    def journal(name):
        return HaltJournal.initialize(folder / f"{name}.sqlite", f"{SCOPE}:{name}")

    def run(journal, bars, clock, *, connected=True):
        return check_entry(
            journal,
            bars,
            timing=timing,
            cutoff=clock,
            config=config,
            digests=digests,
            connected=connected,
        )

    bars = fixture(opening)
    cases["opening_cutoff"] = run(journal("opening"), bars, nominal)
    delayed = fixture(opening, signal_delay=timedelta(microseconds=1))
    cases["late_signal_bar"] = run(journal("late"), delayed, signal)
    ready = journal("ready")
    cases["cross_with_sizing"] = run(ready, bars, signal)
    cases["duplicate_after_reopen"] = run(HaltJournal(ready.path, ready.run_id), bars, signal)
    cases["over_budget"] = run(journal("budget"), fixture(opening, signal_low="97.00"), signal)
    halted = journal("halted")
    cases["disconnected"] = run(halted, bars, signal, connected=False)
    cases["healthy_after_halt"] = run(HaltJournal(halted.path, halted.run_id), bars, signal)
    return {"scope": SCOPE, "market_input": FEED, "configuration_sha256": digests, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    try:
        if not args.retain:
            with TemporaryDirectory(prefix="opening-h1-rehearsal-") as temporary:
                report = rehearse(Path(temporary), repo)
        else:
            root = checked(_check(args.root, collection=True) / ARCHIVE)
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            folder = Path(mkdtemp(dir=root))
            report = {
                **rehearse(folder, repo),
                "archive": folder.name,
                "recorded_at_utc": now_utc().isoformat(),
            }
            publish_timed_report(folder / "rehearsal.json", report)
    except (ArithmeticError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
