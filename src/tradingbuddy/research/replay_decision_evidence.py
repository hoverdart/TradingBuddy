"""Check replay entry and exit cutoffs using approved bars and verified fills."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from buddycore.accounting import CashAccount
from buddycore.contracts import Bar, Fill, MarketObservation
from buddycore.ledger import FillLedger
from buddycore.risk import EntryLimits, size_entry
from tradingbuddy.evaluation import EntrySources, entry_inputs_digest
from tradingbuddy.features import MINUTE, TracedMinutes
from tradingbuddy.strategies.entry_rule_trace import EntryRuleTrace
from tradingbuddy.strategies.mandate import SessionRisk, cash_equity, entry_price_cap
from tradingbuddy.strategies.replay import entry_minute, position_exit
from tradingbuddy.strategies.replay_sizing import (
    STARTING_CASH,
    mandate_entry_limits,
    replay_entry_request,
    replay_entry_stop,
)

if TYPE_CHECKING:
    from tradingbuddy.research.replay_evidence import SavedAttempt, SavedScenario


@dataclass
class EntryExplanation:
    sources: EntrySources
    result: dict = field(default_factory=lambda: {"reason": "replay_ended_before_cutoff"})

    def rule_evidence(
        self,
        trace: EntryRuleTrace,
        minutes: TracedMinutes,
        bars: dict[datetime, MarketObservation],
        stop: Decimal | None,
    ) -> dict:
        observations = [
            self.sources.identifier(bars[start + MINUTE]) for start in sorted(minutes.accessed)
        ]
        return {
            "reason": trace.reason,
            "observation_ids": observations,
            "inputs_sha256": entry_inputs_digest(observations),
            "unavailable_minute_starts_utc": [
                start.isoformat() for start in sorted(minutes.missing)
            ],
            "values": {
                name: str(value) if isinstance(value, Decimal) else value
                for name, value in trace.values.items()
            },
            "stop_price": str(stop) if stop is not None else None,
        }


def _entry_blocker(
    pending: SavedAttempt | None,
    entry: Fill | None,
    current: Bar | None,
    risk: SessionRisk,
    cutoff: datetime,
    hold_attempted: bool,
) -> str | None:
    if pending is not None:
        return "order_pending"
    if entry is not None:
        return "position_open"
    if current is None:
        return "current_minute_unavailable"
    if not current.volume:
        return "current_minute_has_no_volume"
    if not risk.entry_allowed(cutoff):
        return "risk_gate"
    if hold_attempted:
        return "control_entry_already_attempted"
    return None


def _check_entry_decision(
    account: CashAccount,
    risk: SessionRisk,
    limits: EntryLimits,
    cap: Decimal,
    stop: Decimal,
    cutoff: datetime,
    buys: dict[datetime, SavedAttempt],
    rejections: dict[datetime, str],
    stops: dict[str, Decimal],
) -> SavedAttempt | str:
    sizing = size_entry(account, replay_entry_request(account, cap, stop), limits)
    if not sizing.shares:
        if rejections.pop(cutoff, None) != sizing.reason:
            raise ValueError(f"missing or incorrect sizing rejection at {cutoff.isoformat()}")
        return sizing.reason
    buy = buys.pop(cutoff, None)
    if (
        buy is None
        or buy.intent.quantity != sizing.shares
        or buy.intent.price_constraint != cap
        or stops[buy.intent.client_order_id] != stop
    ):
        raise ValueError(f"missing or incorrect buy decision at {cutoff.isoformat()}")
    risk.attempts += 1
    risk.last_attempt = cutoff
    return buy


def verify_decision_policy(
    scenario: SavedScenario,
    session_hours: dict[date, tuple[datetime, datetime]],
    bars_by_close: dict[date, dict[datetime, MarketObservation]],
    *,
    explanations: dict[datetime, EntryExplanation] | None = None,
) -> tuple[int, int, int, int]:
    evidence = scenario.execution_evidence
    assert evidence.entries is not None
    stops = {entry.order_id: entry.stop_price for entry in evidence.entries}
    attempts = {attempt.intent.client_order_id: attempt for attempt in evidence.attempts}
    exits = {exit_.entry_fill_id: exit_ for exit_ in evidence.exits}
    buys, rejections = {}, {}
    for attempt in evidence.attempts:
        if attempt.intent.side == "buy":
            if attempt.intent.available_at in buys:
                raise ValueError("multiple saved buys at one entry cutoff")
            buys[attempt.intent.available_at] = attempt
    for event in scenario.events:
        if event.reason in {"budget", "invalid_stop"}:
            if event.at in rejections:
                raise ValueError("multiple saved rejections at one entry cutoff")
            rejections[event.at] = event.reason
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
    applied, checked = set(), set()
    events: list[tuple[datetime, str]] = []
    sessions_processed = entry_cutoffs = risk_halts = 0
    terminal_reason = None
    explanations = explanations or {}
    if scenario.arm == "cash":
        for explanation in explanations.values():
            explanation.result = {"reason": "cash_control"}
    for day, (opening, close) in session_hours.items():
        sessions_processed += 1
        account = account.advance(day)
        opening_equity = cash_equity(account)
        risk = SessionRisk.start(day, opening_equity, carry, scenario.profit_stop)
        limits = mandate_entry_limits(opening_equity)
        day_fills = fills_by_day.get(day, {})
        bars = bars_by_close.get(day, {})
        visible: dict[datetime, Bar] = {}
        hold_attempted = False
        cutoff = opening + MINUTE
        while cutoff <= close:
            explanation = explanations.get(cutoff)
            explain_here = explanation is not None
            fill = day_fills.get(cutoff)
            if (
                pending is not None
                and pending.checked_at == cutoff
                and pending.status != "session_ended_before_execution"
            ):
                if pending.fill_id != (fill.fill_id if fill is not None else None):
                    raise ValueError("execution does not match the pending replay order")
                if fill is None:
                    if pending.intent.side == "sell":
                        events.append((cutoff, "exit_unfilled"))
                        terminal_reason = "exit_unfilled"
                        if explain_here:
                            explanation.result = {
                                "reason": "exit_unfilled",
                                "order_id": pending.intent.client_order_id,
                            }
                        halted = True
                        break
                    events.append((cutoff, "entry_expired"))
                finished, pending = pending, None
            else:
                finished = None
            if fill is not None:
                intent = attempts[fill.broker_order_id].intent
                if finished is None:
                    raise ValueError("fill has no matching policy decision at its execution cutoff")
                account = ledger.apply(intent, fill).account
                applied.add(fill.fill_id)
                entry = fill if intent.side == "buy" else None

            observation = bars.get(cutoff)
            current = (
                observation.bar
                if observation is not None and observation.available_at <= cutoff
                else None
            )
            if current is not None:
                visible[current.start] = current
            equity = cash_equity(account)
            if entry is not None:
                if current is None:
                    raise ValueError("held position has no approved minute at its exit cutoff")
                equity += entry.quantity * current.close
            prior_halt = risk.halt
            risk.mark(equity)
            if risk.halt is not None and risk.halt != prior_halt:
                risk_halts += 1
                events.append((cutoff, risk.halt))
            if entry is None and risk.halt in {"weekly_halt", "drawdown_halt"}:
                terminal_reason = risk.halt
                if explain_here:
                    explanation.result = {"reason": "risk_gate", "risk_halt": risk.halt}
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
                    events.append((cutoff, decision.reason))
            reason = "cash_control" if scenario.arm == "cash" else "outside_entry_window"
            rule_detail = None
            if scenario.arm != "cash" and entry_minute(opening, close, cutoff):
                entry_cutoffs += 1
                reason = _entry_blocker(pending, entry, current, risk, cutoff, hold_attempted)
                if reason is None:
                    inspected = TracedMinutes(visible, track_missing=True) if explain_here else None
                    trace = EntryRuleTrace() if inspected is not None else None
                    stop = replay_entry_stop(
                        scenario.arm,
                        scenario.hypothesis or "H1",
                        inspected if inspected is not None else visible,
                        opening=opening,
                        closing=close,
                        cutoff=cutoff,
                        trace=trace,
                    )
                    if inspected is not None:
                        rule_detail = explanation.rule_evidence(trace, inspected, bars, stop)
                    if stop is None:
                        reason = "entry_rule_not_satisfied"
                    else:
                        hold_attempted = scenario.arm == "buy_and_hold"
                        cap = entry_price_cap(current.close)
                        reason = "purchase_cap_below_tick"
                        if cap > 0:
                            result = _check_entry_decision(
                                account, risk, limits, cap, stop, cutoff, buys, rejections, stops
                            )
                            if isinstance(result, str):
                                events.append((cutoff, result))
                                reason = result
                            else:
                                pending = result
                                reason = "buy_proposed"
            if explain_here:
                explanation.result = {"reason": reason}
                if rule_detail is not None:
                    explanation.result["entry_rule"] = rule_detail
                if reason in {"buy_proposed", "order_pending"}:
                    explanation.result["order_id"] = pending.intent.client_order_id
                elif reason == "position_open":
                    explanation.result["entry_fill_id"] = entry.fill_id
                elif reason == "risk_gate":
                    explanation.result.update(
                        risk_halt=risk.halt,
                        profit_stop_reached=risk.profit_reached,
                        prior_entry_attempts=risk.attempts,
                        last_entry_attempt_at_utc=risk.last_attempt.isoformat()
                        if risk.last_attempt is not None
                        else None,
                    )
                if current is not None:
                    explanation.result["current_minute_start_utc"] = current.start.isoformat()
                    explanation.result["current_minute_available_at_utc"] = (
                        observation.available_at.isoformat()
                    )
                    explanation.result["current_observation_id"] = explanation.sources.identifier(
                        observation
                    )
                elif reason == "current_minute_unavailable":
                    explanation.result["expected_current_minute_start_utc"] = (
                        cutoff - MINUTE
                    ).isoformat()
            if scenario.arm == "cash":
                # While flat, intraday marks cannot change without a fill.
                break
            cutoff += MINUTE
        carry = risk.carry
        if entry is not None:
            events.append((cutoff if halted else close, "unresolved_position"))
            terminal_reason = terminal_reason or "unresolved_position"
            halted = True
        if halted:
            stopped_at = min(cutoff, close)
            for requested_at, detail in explanations.items():
                if requested_at > stopped_at:
                    detail.result.update(
                        terminal_reason=terminal_reason, stopped_at_utc=stopped_at.isoformat()
                    )
            break

    if applied != {fill.fill_id for fill in evidence.fills} or checked != exits.keys():
        raise ValueError("saved fills or exits are outside the reconstructed position lifecycle")
    if buys or rejections:
        raise ValueError("saved buy or sizing rejection is outside the reconstructed entry policy")
    reported_sessions = scenario.sessions_processed
    if reported_sessions is not None and sessions_processed != reported_sessions:
        raise ValueError("saved session count disagrees with the reconstructed exit policy")
    if scenario.halted is not None and halted != scenario.halted:
        raise ValueError("saved halt flag disagrees with the reconstructed exit policy")
    if scenario.unresolved_position is not None and scenario.unresolved_position != (
        entry is not None
    ):
        raise ValueError(
            "saved unresolved position flag disagrees with the reconstructed lifecycle"
        )
    if events != [(event.at, event.reason) for event in scenario.events]:
        raise ValueError("saved event stream disagrees with the reconstructed lifecycle")
    return len(checked), risk_halts, entry_cutoffs, len(events)
