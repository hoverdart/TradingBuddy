"""Run the draft minute-bar protocol against synthetic observations only."""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from buddycore.accounting import CashAccount
from buddycore.contracts import Bar, Fill, MarketObservation, OrderIntent, utc
from buddycore.execution.sim import MinuteExecutionStatus, SubsequentMinuteSimulator
from buddycore.ledger import FillLedger, Posting
from buddycore.risk import EntryLimits, EntryRequest, size_entry
from tradingbuddy.data.calendar import schedule
from tradingbuddy.features import MINUTE, TracedMinutes
from tradingbuddy.strategies.mandate import (
    Arm,
    RiskCarry,
    SessionRisk,
    cash_equity,
    control_stop,
    entry_price_cap,
    sell_fee,
)
from tradingbuddy.strategies.replay import (
    TIMED_FLATTEN_LEAD,
    ExitReason,
    Hypothesis,
    entry_minute,
    evaluate_exit,
    execution_minute,
    strategy_stop,
)


@dataclass(frozen=True)
class ExitEvidence:
    entry_fill_id: str
    exit_order_id: str
    stop_price: Decimal | None
    stop_observation: MarketObservation | None


@dataclass(frozen=True)
class ReplayEvent:
    at: datetime
    reason: str
    exit_evidence: ExitEvidence | None = None


@dataclass(frozen=True)
class ExecutionAttempt:
    intent: OrderIntent
    execution_start: datetime
    checked_at: datetime
    status: MinuteExecutionStatus | Literal["session_ended_before_execution"]
    observation: MarketObservation | None
    fill_id: str | None


@dataclass(frozen=True)
class EntryEvidence:
    order_id: str
    stop_price: Decimal
    observations: tuple[MarketObservation, ...]


@dataclass(frozen=True)
class ReplayResult:
    account: CashAccount
    postings: tuple[Posting, ...]
    events: tuple[ReplayEvent, ...]
    halted: bool
    risk_carry: RiskCarry | None = None
    execution_attempts: tuple[ExecutionAttempt, ...] = ()
    entry_evidence: tuple[EntryEvidence, ...] = ()


def _run_session(
    observations: Iterable[MarketObservation],
    *,
    hypothesis: Hypothesis,
    account: CashAccount,
    symbol: str,
    feed: str,
    limits: EntryLimits | None = None,
    simulator: SubsequentMinuteSimulator,
    entry_cap: Decimal | None = None,
    fee_per_fill: Decimal | None = None,
    arm: Arm = "strategy",
    carry: RiskCarry | None = None,
    profit_stop: bool = False,
    retain_entry_evidence: bool = False,
) -> ReplayResult:
    """Exercise wiring with explicit fixture values and zero additional delay."""
    if account.position is not None:
        raise ValueError("synthetic runner requires a flat opening account")
    if entry_cap is not None and (not entry_cap.is_finite() or entry_cap <= 0):
        raise ValueError("positive finite fixture entry cap required")
    if fee_per_fill is not None and (not fee_per_fill.is_finite() or fee_per_fill < 0):
        raise ValueError("finite nonnegative fixture fee required")
    session = schedule(account.session_date.isoformat(), account.session_date.isoformat()).iloc[0]
    opening, closing = map(utc, (session["open"], session["close"]))
    by_close = {}
    for observation in observations:
        bar = observation.bar
        if (
            bar is None
            or observation.feed != feed
            or observation.symbol != symbol
            or observation.session_date != account.session_date
            or observation.adjustment != "raw"
            or not opening <= bar.start < bar.end <= closing
            or bar.end - bar.start != MINUTE
            or (bar.start - opening) % MINUTE
            or bar.end in by_close
        ):
            raise ValueError("expected unique minute bars for this symbol and session")
        if observation.available_at < bar.end:
            raise ValueError("replay bar marked available before completion")
        by_close[bar.end] = observation

    account = account.advance(account.session_date)
    use_mandate = entry_cap is None and fee_per_fill is None
    if not use_mandate and (entry_cap is None or fee_per_fill is None):
        raise ValueError("fixture cap and fee must be supplied together")
    if use_mandate and symbol != "XLF":
        raise ValueError("mandate allows XLF only")
    equity = cash_equity(account)
    if use_mandate:
        limits = EntryLimits(
            session_open_equity=equity, notional_fraction="0.30", planned_loss_fraction="0.002"
        )
    if limits is None:
        raise ValueError("fixture risk limits are required")
    risk = SessionRisk.start(account.session_date, equity, carry, profit_stop)
    ledger = FillLedger(account)
    events = []
    attempts = []
    entries = []
    entry: Fill | None = None
    pending: OrderIntent | None = None
    expected: datetime | None = None
    stop: Decimal | None = None
    halted = False
    hold_attempted = False
    release_order = sorted(by_close, key=lambda end: (by_close[end].available_at, end))
    unseen = deque(by_close[end] for end in release_order)
    trace = TracedMinutes() if retain_entry_evidence else None
    visible: dict[datetime, Bar] = trace if trace is not None else {}
    cutoff = opening + MINUTE
    while cutoff <= closing:
        late_observations = []
        while unseen and unseen[0].available_at <= cutoff:
            released = unseen.popleft()
            bar = released.bar
            if bar is not None:
                visible[bar.start] = bar
                if bar.end < cutoff:
                    late_observations.append(released)
        observation = by_close.get(cutoff)
        if pending is not None and expected is not None and cutoff == expected + MINUTE:
            execution = simulator.evaluate(
                pending,
                observation,
                as_of=cutoff,
                fees=fee_per_fill or Decimal(0),
                execution_start=expected,
            )
            fill = execution.fill
            attempts.append(
                ExecutionAttempt(
                    pending,
                    expected,
                    cutoff,
                    execution.status,
                    execution.observation,
                    fill.fill_id if fill is not None else None,
                )
            )
            if fill is not None:
                if use_mandate and pending.side == "sell":
                    fill = fill.model_copy(
                        update={"fees": sell_fee(fill.price, int(fill.quantity))}
                    )
                account = ledger.apply(pending, fill).account
                entry = fill if pending.side == "buy" else None
            elif pending.side == "sell":
                events.append(ReplayEvent(cutoff, "exit_unfilled"))
                halted = True
                break
            else:
                events.append(ReplayEvent(cutoff, "entry_expired"))
            pending = None
        current = (
            observation.bar
            if observation is not None and observation.available_at <= cutoff
            else None
        )
        if use_mandate and (account.position is None or current is not None):
            equity = cash_equity(account)
            if account.position is not None and current is not None:
                equity += account.position.shares * current.close
            old_halt = risk.halt
            risk.mark(equity)
            if risk.halt != old_halt and risk.halt is not None:
                events.append(ReplayEvent(cutoff, risk.halt))
            if risk.halt in ("weekly_halt", "drawdown_halt") and account.position is None:
                halted = True
                break
        if pending is None:
            side: Literal["buy", "sell"] | None = None
            reason: ExitReason | Literal["protective_exit"] | None = None
            stop_observation: MarketObservation | None = None
            if entry is not None and stop is not None:
                decision = evaluate_exit(
                    entry,
                    stop,
                    observation,
                    as_of=cutoff,
                    session_close=closing,
                    horizon_minutes=60 if hypothesis == "H3" else 20,
                    late_observations=late_observations,
                )
                reason = decision.reason if decision is not None else None
                if arm == "buy_and_hold" and reason != "flatten":
                    reason = "flatten" if cutoff >= closing - TIMED_FLATTEN_LEAD else None
                if use_mandate and risk.halt is not None:
                    reason = "protective_exit"
                if reason is not None:
                    side, quantity = "sell", int(entry.quantity)
                    if reason == "stop" and decision is not None:
                        stop_observation = decision.stop_observation
            elif (
                entry is None
                and current is not None
                and current.volume
                and (not use_mandate or risk.entry_allowed(cutoff))
                and not (arm == "buy_and_hold" and hold_attempted)
            ):
                if trace is not None:
                    trace.accessed.clear()
                if arm == "strategy":
                    stop = (
                        strategy_stop(hypothesis, visible, opening=opening, cutoff=cutoff)
                        if entry_minute(opening, closing, cutoff)
                        else None
                    )
                else:
                    stop = control_stop(
                        arm,
                        hypothesis,
                        visible,
                        cutoff=cutoff,
                        opening=opening,
                        closing=closing,
                    )
                if stop is not None:
                    hold_attempted = arm == "buy_and_hold"
                    cap = entry_price_cap(current.close) if entry_cap is None else entry_cap
                    if cap > 0:
                        shares = max(1, int(account.settled_cash // cap))
                        entry_fee = fee_per_fill or Decimal(0)
                        request = EntryRequest(
                            shares=shares,
                            entry_price=cap,
                            stop_price=stop,
                            estimated_entry_fees=entry_fee,
                            estimated_round_trip_fees=(
                                sell_fee(cap, shares) if use_mandate else 2 * entry_fee
                            ),
                        )
                        sizing = size_entry(account, request, limits)
                        if sizing.shares:
                            side, quantity = "buy", sizing.shares
                            risk.attempts += 1
                            risk.last_attempt = cutoff
                        else:
                            events.append(ReplayEvent(cutoff, sizing.reason))
            if side is not None:
                expected = execution_minute(cutoff, additional_delay=timedelta(0))
                identity = f"{arm}:{hypothesis}:{symbol}:{cutoff.isoformat()}:{side}"
                pending = OrderIntent(
                    event_time=cutoff,
                    available_at=cutoff,
                    session_date=account.session_date,
                    client_order_id=identity,
                    decision_id=identity,
                    risk_id=identity,
                    mode="replay",
                    symbol=symbol,
                    side=side,
                    notional=None,
                    quantity=quantity,
                    order_type="market",
                    price_constraint=cap if side == "buy" else None,
                    status="proposed",
                    submission_deadline=expected + 2 * MINUTE,
                )
                if side == "buy" and trace is not None:
                    assert stop is not None
                    starts = sorted(trace.accessed | {cutoff - MINUTE})
                    entries.append(
                        EntryEvidence(
                            pending.client_order_id,
                            stop,
                            tuple(by_close[start + MINUTE] for start in starts),
                        )
                    )
                if reason is not None:
                    assert entry is not None
                    evidence = ExitEvidence(
                        entry_fill_id=entry.fill_id,
                        exit_order_id=pending.client_order_id,
                        stop_price=stop if stop_observation is not None else None,
                        stop_observation=stop_observation,
                    )
                    events.append(ReplayEvent(cutoff, reason, evidence))
        cutoff += MINUTE
    if pending is not None and expected is not None and expected + MINUTE > closing:
        attempts.append(
            ExecutionAttempt(
                pending, expected, closing, "session_ended_before_execution", None, None
            )
        )
    if account.position is not None:
        events.append(ReplayEvent(cutoff if halted else closing, "unresolved_position"))
        halted = True
    return ReplayResult(
        account,
        ledger.postings,
        tuple(events),
        halted,
        risk.carry if use_mandate else None,
        execution_attempts=tuple(attempts),
        entry_evidence=tuple(entries),
    )


def run_synthetic_session(
    observations: Iterable[MarketObservation],
    *,
    hypothesis: Hypothesis,
    account: CashAccount,
    symbol: str,
    simulator: SubsequentMinuteSimulator,
    limits: EntryLimits | None = None,
    entry_cap: Decimal | None = None,
    fee_per_fill: Decimal | None = None,
    arm: Arm = "strategy",
    carry: RiskCarry | None = None,
    profit_stop: bool = False,
) -> ReplayResult:
    return _run_session(
        observations,
        hypothesis=hypothesis,
        account=account,
        symbol=symbol,
        feed="synthetic",
        simulator=simulator,
        limits=limits,
        entry_cap=entry_cap,
        fee_per_fill=fee_per_fill,
        arm=arm,
        carry=carry,
        profit_stop=profit_stop,
        retain_entry_evidence=True,
    )


def run_synthetic_mandate(
    sessions: Iterable[tuple[date, Iterable[MarketObservation]]],
    *,
    hypothesis: Hypothesis,
    simulator: SubsequentMinuteSimulator,
    arm: Arm = "strategy",
    profit_stop: bool = False,
) -> tuple[ReplayResult, ...]:
    return _run_mandate(
        sessions,
        hypothesis=hypothesis,
        simulator=simulator,
        arm=arm,
        profit_stop=profit_stop,
        feed="synthetic",
        retain_entry_evidence=True,
    )


def _run_mandate(
    sessions: Iterable[tuple[date, Iterable[MarketObservation]]],
    *,
    hypothesis: Hypothesis,
    simulator: SubsequentMinuteSimulator,
    arm: Arm,
    profit_stop: bool,
    feed: str,
    retain_entry_evidence: bool = False,
) -> tuple[ReplayResult, ...]:
    """Start an independent $1,000 account and carry settlement and risk forward."""
    results = []
    for session_date, observations in sessions:
        if results:
            previous = results[-1]
            if session_date <= previous.account.session_date:
                raise ValueError("sessions must be strictly chronological")
            account = previous.account.advance(session_date)
            carry = previous.risk_carry
        else:
            account = CashAccount(session_date=session_date, settled_cash=Decimal(1000))
            carry = None
        result = _run_session(
            observations,
            hypothesis=hypothesis,
            account=account,
            symbol="XLF",
            feed=feed,
            simulator=simulator,
            arm=arm,
            carry=carry,
            profit_stop=profit_stop,
            retain_entry_evidence=retain_entry_evidence,
        )
        results.append(result)
        if result.halted:
            break
    return tuple(results)
