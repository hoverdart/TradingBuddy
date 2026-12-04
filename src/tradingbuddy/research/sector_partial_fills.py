"""Replay explicit partial fills and cancellations in the synthetic sector rehearsal."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

from buddycore.contracts import Fill, MarketObservation, OrderIntent, Record, utc
from tradingbuddy.research.sector_rebalance import SYMBOLS, Wallet, quote_failures, sector_session


class OrderUpdate(Record):
    event_id: str
    client_order_id: str
    action: Literal["activate", "cancel"]


@dataclass(frozen=True)
class OrderState:
    intent: OrderIntent
    remaining: Decimal
    status: Literal["planned", "open", "filled", "cancelled", "cash_denied", "sales_pending"]
    active_at: datetime | None = None
    last_fill_at: datetime | None = None

    @property
    def reserved_cash(self) -> Decimal:
        if self.status == "open" and self.intent.side == "buy":
            return self.remaining * self.intent.price_constraint
        return Decimal(0)


@dataclass(frozen=True)
class PartialRebalance:
    wallet: Wallet
    status: str
    quote_failures: Mapping[str, str]
    orders: tuple[OrderState, ...] = ()
    fills: tuple[Fill, ...] = ()

    @property
    def reserved_cash(self) -> Decimal:
        return sum((order.reserved_cash for order in self.orders), Decimal(0))


def _validate_plan(intents, cutoff, clock):
    if len({intent.symbol for intent in intents}) != len(intents):
        raise ValueError("Use at most one synthetic limit instruction per symbol")
    orders = {}
    for intent in intents:
        if (
            intent.client_order_id in orders
            or intent.symbol not in SYMBOLS
            or intent.mode != "replay"
            or intent.order_type != "limit"
            or intent.price_constraint is None
            or intent.quantity is None
            or intent.quantity != intent.quantity.to_integral_value()
            or intent.event_time != cutoff
            or intent.available_at != cutoff
            or intent.session_date != clock.date
            or not cutoff < intent.submission_deadline <= clock.close_at
        ):
            raise ValueError("Invalid synthetic limit instruction")
        orders[intent.client_order_id] = OrderState(intent, intent.quantity, "planned")
    return orders


def _update(event, orders, wallet):
    state = orders[event.client_order_id]
    intent = state.intent
    if event.action == "cancel":
        if state.status != "open" or event.event_time < (state.last_fill_at or state.active_at):
            raise ValueError("Cancellation requires an active instruction")
        return OrderState(intent, state.remaining, "cancelled", state.active_at, state.last_fill_at)
    if state.status != "planned" or event.available_at >= intent.submission_deadline:
        raise ValueError("Activation requires a fresh instruction before its deadline")
    if intent.side == "buy":
        if any(
            order.intent.side == "sell" and order.status in ("planned", "open")
            for order in orders.values()
        ):
            return OrderState(intent, state.remaining, "sales_pending")
        reserved = sum((order.reserved_cash for order in orders.values()), Decimal(0))
        if state.remaining * intent.price_constraint > wallet.cash.settled_cash - reserved:
            return OrderState(intent, state.remaining, "cash_denied")
    else:
        held = sum(pos.shares for pos in wallet.holdings if pos.symbol == intent.symbol)
        if state.remaining > held:
            raise ValueError("Activation exceeds the currently held shares")
    return OrderState(intent, state.remaining, "open", event.available_at)


def _reduce_fill(event: Fill, state: OrderState) -> OrderState:
    intent = state.intent
    remaining = state.remaining - event.quantity
    wrong_price = (
        event.price > intent.price_constraint
        if intent.side == "buy"
        else event.price < intent.price_constraint
    )
    if (
        state.status != "open"
        or not state.active_at < event.event_time < intent.submission_deadline
        or (state.last_fill_at is not None and event.event_time < state.last_fill_at)
        or event.symbol != intent.symbol
        or event.quantity != event.quantity.to_integral_value()
        or remaining < 0
        or event.remaining_quantity != remaining
        or event.fees != 0
        or wrong_price
    ):
        raise ValueError("Fill disagrees with the active instruction or remaining shares")
    return OrderState(
        intent, remaining, "open" if remaining else "filled", state.active_at, event.event_time
    )


def replay_partial_rebalance(
    opening: Wallet,
    decision_quotes: Sequence[MarketObservation],
    decision_at: datetime,
    *,
    intents: Sequence[OrderIntent],
    evidence: Sequence[OrderUpdate | Fill],
    as_of: datetime,
) -> PartialRebalance:
    decision_at, as_of = utc(decision_at), utc(as_of)
    clock = sector_session(decision_at)
    if not clock.scheduled or opening.cash.session_date >= clock.date or as_of < decision_at:
        raise ValueError("Replay requires a scheduled decision and its original pre-session wallet")
    wallet = opening.advance(clock.date)
    failures = quote_failures(decision_quotes, clock.date, clock.open_at, decision_at)
    if failures:
        if any(event.available_at <= as_of for event in evidence):
            raise ValueError("Visible execution evidence conflicts with the blocked decision")
        return PartialRebalance(wallet, "quotes_blocked", failures)

    orders = _validate_plan(intents, decision_at, clock)
    seen = {}
    fills = []
    previous = decision_at
    for event in evidence:
        if event.available_at > as_of:
            continue
        is_fill = isinstance(event, Fill)
        identifier = ("fill", event.fill_id) if is_fill else ("update", event.event_id)
        if identifier in seen:
            if seen[identifier] != event:
                raise ValueError("Conflicting event identifier requires reconciliation")
            continue
        if (
            event.session_date != clock.date
            or not decision_at < event.event_time < clock.close_at
            or event.available_at < previous
        ):
            raise ValueError("Execution evidence is out of order or outside the scheduled session")
        name = event.broker_order_id if is_fill else event.client_order_id
        if name not in orders:
            raise ValueError("Execution evidence refers to an unknown instruction")
        if is_fill:
            state = _reduce_fill(event, orders[name])
            wallet = wallet.post(state.intent, event, clock.settles_on)
            fills.append(event)
        else:
            state = _update(event, orders, wallet)
        orders[name] = state
        seen[identifier] = event
        previous = event.available_at
    return PartialRebalance(wallet, "quotes_eligible", {}, tuple(orders.values()), tuple(fills))
