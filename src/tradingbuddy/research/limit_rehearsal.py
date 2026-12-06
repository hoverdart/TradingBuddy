"""Apply explicit synthetic limit-order events in their observed order."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from buddycore.contracts import Fill, OrderIntent, PositiveDecimal, Record

BrokerOrderID = Annotated[str, StringConstraints(pattern=r"\S")]


class BrokerLimitOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: BrokerOrderID
    symbol: str
    side: Literal["buy", "sell"]
    order_type: Literal["limit"]
    quantity: PositiveDecimal
    limit_price: PositiveDecimal


class OrderUpdate(Record):
    event_id: str
    client_order_id: str
    action: Literal["activate", "cancel"]
    broker_order: BrokerLimitOrder | None = Field(
        default=None, exclude_if=lambda order: order is None
    )


@dataclass(frozen=True)
class OrderState:
    intent: OrderIntent
    remaining: Decimal
    status: Literal["planned", "open", "filled", "cancelled", "cash_denied", "sales_pending"]
    active_at: datetime | None = None
    last_fill_at: datetime | None = None
    cancelled_at: datetime | None = None
    broker_order_id: str | None = None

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


def _update(event, orders, wallet, require_broker_order):
    state = orders[event.client_order_id]
    intent = state.intent
    broker = event.broker_order
    if require_broker_order != (broker is not None):
        raise ValueError("Broker identity evidence must match the synthetic order fixture")
    if broker is not None and (
        broker.symbol != intent.symbol
        or broker.side != intent.side
        or broker.order_type != intent.order_type
        or broker.quantity != intent.quantity
        or broker.limit_price != intent.price_constraint
    ):
        raise ValueError("Broker order terms disagree with the saved instruction")
    if event.action == "cancel":
        if state.status != "open" or event.event_time < (state.last_fill_at or state.active_at):
            raise ValueError("Cancellation requires an active instruction")
        if broker is not None and broker.order_id != state.broker_order_id:
            raise ValueError("Cancellation broker order ID disagrees with the saved binding")
        return replace(state, status="cancelled", cancelled_at=event.event_time)
    activated_at = event.event_time if broker is not None else event.available_at
    if state.status != "planned" or activated_at >= intent.submission_deadline:
        raise ValueError("Activation requires a fresh instruction before its deadline")
    if intent.side == "buy":
        if any(
            order.intent.side == "sell" and order.status in ("planned", "open")
            for order in orders.values()
        ):
            if broker is not None:
                raise ValueError("Broker accepted a buy while a sale was pending")
            return OrderState(intent, state.remaining, "sales_pending")
        reserved = sum((order.reserved_cash for order in orders.values()), Decimal(0))
        if state.remaining * intent.price_constraint > wallet.cash.settled_cash - reserved:
            if broker is not None:
                raise ValueError("Broker accepted a buy beyond available settled cash")
            return OrderState(intent, state.remaining, "cash_denied")
    else:
        held = sum(pos.shares for pos in wallet.holdings if pos.symbol == intent.symbol)
        if state.remaining > held:
            raise ValueError("Activation exceeds the currently held shares")
    return OrderState(
        intent,
        state.remaining,
        "open",
        activated_at,
        broker_order_id=broker.order_id if broker is not None else None,
    )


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
    require_broker_order=False,
):
    """Fold the visible receipts over a fixture wallet with settled cash and holdings."""
    session = wallet.cash.session_date
    orders = _validate_plan(intents, decision_at, session, close_at, symbols)
    seen = {}
    broker_bindings = {}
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
        if is_fill:
            name = (
                broker_bindings.get(event.broker_order_id)
                if require_broker_order
                else event.broker_order_id
            )
        else:
            name = event.client_order_id
        if name not in orders:
            raise ValueError("Execution evidence refers to an unknown instruction")
        if is_fill:
            state = _reduce_fill(event, orders[name])
            wallet = wallet.post(state.intent, event, settles_on)
            fills.append(event)
        else:
            state = _update(event, orders, wallet, require_broker_order)
            if event.action == "activate" and state.broker_order_id is not None:
                if state.broker_order_id in broker_bindings:
                    raise ValueError("Broker order ID is already bound to an instruction")
                broker_bindings[state.broker_order_id] = name
        orders[name] = state
        seen[identifier] = event
        previous = event.available_at
    return wallet, tuple(orders.values()), tuple(fills)
