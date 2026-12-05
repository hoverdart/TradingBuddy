"""Reconstruct held-position exit clocks from approved bars and verified fills."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import TYPE_CHECKING

from buddycore.accounting import CashAccount
from buddycore.contracts import Fill, MarketObservation
from buddycore.ledger import FillLedger
from tradingbuddy.features import MINUTE
from tradingbuddy.strategies.mandate import SessionRisk, cash_equity
from tradingbuddy.strategies.replay import position_exit
from tradingbuddy.strategies.replay_sizing import STARTING_CASH

if TYPE_CHECKING:
    from tradingbuddy.research.replay_evidence import SavedAttempt, SavedScenario

HALT_REASONS = {"daily_halt", "weekly_halt", "drawdown_halt"}


def verify_exit_policy(
    scenario: SavedScenario,
    session_hours: dict[date, tuple[datetime, datetime]],
    bars_by_close: dict[date, dict[datetime, MarketObservation]],
) -> tuple[int, int]:
    evidence = scenario.execution_evidence
    assert evidence.entries is not None
    stops = {entry.order_id: entry.stop_price for entry in evidence.entries}
    attempts = {attempt.intent.client_order_id: attempt for attempt in evidence.attempts}
    exits = {exit_.entry_fill_id: exit_ for exit_ in evidence.exits}
    fills_by_day = defaultdict(dict)
    for fill in evidence.fills:
        day = fills_by_day[fill.session_date]
        if fill.available_at in day:
            raise ValueError("exit policy permits only one replay fill at each cutoff")
        day[fill.available_at] = fill

    account = CashAccount(session_date=next(iter(session_hours)), settled_cash=STARTING_CASH)
    ledger = FillLedger(account)
    carry = None
    entry: Fill | None = None
    pending: SavedAttempt | None = None
    halted = False
    applied, checked, risk_halts = set(), set(), []
    sessions_processed = 0
    for day, (opening, close) in session_hours.items():
        sessions_processed += 1
        account = account.advance(day)
        risk = SessionRisk.start(day, cash_equity(account), carry, scenario.profit_stop)
        day_fills = fills_by_day.get(day, {})
        bars = bars_by_close.get(day, {})
        cutoff = opening + MINUTE
        while cutoff <= close:
            if (
                pending is not None
                and pending.checked_at == cutoff
                and pending.status != "session_ended_before_execution"
                and pending.fill_id is None
            ):
                halted = True
                break
            fill = day_fills.get(cutoff)
            if fill is not None:
                intent = attempts[fill.broker_order_id].intent
                if intent.side == "sell":
                    if pending is None or pending.fill_id != fill.fill_id:
                        raise ValueError("sale fill has no matching triggered exit")
                    pending = None
                account = ledger.apply(intent, fill).account
                applied.add(fill.fill_id)
                entry = fill if intent.side == "buy" else None

            observation = bars.get(cutoff)
            equity = cash_equity(account)
            if entry is not None:
                if observation is None or observation.bar is None:
                    raise ValueError("held position has no approved minute at its exit cutoff")
                equity += entry.quantity * observation.bar.close
            prior_halt = risk.halt
            risk.mark(equity)
            if risk.halt != prior_halt:
                risk_halts.append((cutoff, risk.halt))
            if entry is None and risk.halt in {"weekly_halt", "drawdown_halt"}:
                halted = True
                break
            if entry is not None and pending is None:
                decision = position_exit(
                    entry,
                    stops[entry.broker_order_id],
                    observation,
                    as_of=cutoff,
                    session_close=close,
                    horizon_minutes=60 if scenario.hypothesis == "H3" else 20,
                    hold_until_flatten=scenario.arm == "buy_and_hold",
                    halted=risk.halt is not None,
                )
                if decision is not None:
                    recorded = exits.get(entry.fill_id)
                    if (
                        recorded is None
                        or recorded.at != cutoff
                        or recorded.reason != decision.reason
                        or recorded.stop_observation != decision.stop_observation
                    ):
                        raise ValueError(
                            "saved exit disagrees with the first policy trigger "
                            f"at {cutoff.isoformat()}"
                        )
                    pending = attempts[recorded.exit_order_id]
                    checked.add(entry.fill_id)
            if not day_fills:
                # While flat, intraday marks cannot change without a fill.
                break
            cutoff += MINUTE
        carry = risk.carry
        if halted or entry is not None:
            halted = True
            break

    if applied != {fill.fill_id for fill in evidence.fills} or checked != exits.keys():
        raise ValueError("saved fills or exits are outside the reconstructed position lifecycle")
    reported_sessions = scenario.sessions_processed
    if reported_sessions is not None and sessions_processed != reported_sessions:
        raise ValueError("saved session count disagrees with the reconstructed exit policy")
    if scenario.halted is not None and halted != scenario.halted:
        raise ValueError("saved halt flag disagrees with the reconstructed exit policy")
    if risk_halts != [
        (event.at, event.reason) for event in scenario.events if event.reason in HALT_REASONS
    ]:
        raise ValueError("saved risk halts disagree with the reconstructed marks")
    return len(checked), len(risk_halts)
