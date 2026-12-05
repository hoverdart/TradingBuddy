"""Apply explicit synthetic limit-order events in their observed order."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Literal

from buddycore.contracts import Fill, OrderIntent, Record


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
    cancelled_at: datetime | None = None

    @property
    def reserved_cash(self) -> Decimal:
        if self.status == "open" and self.intent.side == "buy":
            return self.remaining * self.intent.price_constraint
        return Decimal(0)


def _validate_plan(intents, cutoff, session, close_at, symbols):
    if len({intent.symbol for intent in intents}) != len(intents):
        raise ValueError("Use at most one synthetic limit instruction per symbol")
    orders = {}
    for intent in intents:
        if (
            intent.client_order_id in orders
            or intent.symbol not in symbols
            or intent.mode != "replay"
            or intent.order_type != "limit"
            or intent.price_constraint is None
            or intent.quantity is None
            or intent.quantity != intent.quantity.to_integral_value()
            or intent.event_time != cutoff
            or intent.available_at != cutoff
            or intent.session_date != session
            or not cutoff < intent.submission_deadline <= close_at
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
        return replace(state, status="cancelled", cancelled_at=event.event_time)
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
    preceded_cancellation = (
        state.status == "cancelled"
        and state.cancelled_at is not None
        and event.event_time < state.cancelled_at
    )
    wrong_price = (
        event.price > intent.price_constraint
        if intent.side == "buy"
        else event.price < intent.price_constraint
    )
    if (
        (state.status != "open" and not preceded_cancellation)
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
    return replace(
        state,
        remaining=remaining,
        status=state.status if remaining else "filled",
        last_fill_at=event.event_time,
    )


def replay_limit_evidence(
    wallet,
    *,
    symbols,
    intents,
    evidence,
    decision_at,
    as_of,
    close_at,
    settles_on,
):
    """Fold the visible receipts over a fixture wallet with settled cash and holdings."""
    session = wallet.cash.session_date
    orders = _validate_plan(intents, decision_at, session, close_at, symbols)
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
            event.session_date != session
            or not decision_at < event.event_time < close_at
            or event.available_at < previous
        ):
            raise ValueError("Execution evidence is out of order or outside the scheduled session")
        name = event.broker_order_id if is_fill else event.client_order_id
        if name not in orders:
            raise ValueError("Execution evidence refers to an unknown instruction")
        if is_fill:
            state = _reduce_fill(event, orders[name])
            wallet = wallet.post(state.intent, event, settles_on)
            fills.append(event)
        else:
            state = _update(event, orders, wallet)
        orders[name] = state
        seen[identifier] = event
        previous = event.available_at
    return wallet, tuple(orders.values()), tuple(fills)
