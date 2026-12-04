"""Build observation-only decisions from verified IEX opening archives."""

import json
from hashlib import sha256
from pathlib import Path

from probe_alpaca_stream import MINUTE, SYMBOLS

from buddycore.clock import ReplayClock
from buddycore.contracts import Decision
from tradingbuddy.data.snapshots import sha256 as file_sha256
from tradingbuddy.features import visible_minutes


def trace_opening(
    session, opening, observations, *, minutes, checkpoints, run_name, config_version
):
    clock = ReplayClock(observations)
    run = f"{run_name}:{session.isoformat()}"
    version = file_sha256(Path(__file__))
    trace = []
    for label, cutoff in checkpoints:
        visible = sorted(clock.visible_bars(cutoff), key=lambda bar: (bar.event_time, bar.symbol))
        serialized = json.dumps([item.model_dump(mode="json") for item in visible], sort_keys=True)
        by_symbol = {
            symbol: visible_minutes(
                (item for item in visible if item.symbol == symbol),
                as_of=cutoff,
                session_open=opening,
            )
            for symbol in SYMBOLS
        }
        completed = [
            opening + offset * MINUTE
            for offset in range(minutes)
            if opening + (offset + 1) * MINUTE <= cutoff
        ]
        missing = [
            {"symbol": symbol, "bar_start_utc": start.isoformat()}
            for symbol, series in by_symbol.items()
            for start in completed
            if start not in series
        ]
        decision = Decision(
            event_time=cutoff,
            available_at=cutoff,
            session_date=session,
            decision_id=f"{run}:{label}",
            as_of=cutoff,
            run_id=run,
            strategy_version="observation-only",
            code_version=version,
            config_version=config_version,
            visible_data_cutoff=cutoff,
            visible_data_hash=sha256(serialized.encode()).hexdigest(),
            features={},
            hypothesis_id="opening-availability-check",
            proposed_side="none",
            proposed_notional=None,
            proposed_limit=None,
            proposed_expiry=None,
            no_trade_reason="opening_bars_unavailable" if missing else "execution_disabled",
        )
        trace.append(
            {
                "checkpoint": label,
                "decision": decision.model_dump(mode="json"),
                "visible_bar_count": len(visible),
                "missing_at_cutoff": missing,
            }
        )
    return trace
