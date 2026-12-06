"""Apply explicit synthetic limit-order events in their observed order."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from buddycore.contracts import Fill, NonnegativeDecimal, OrderIntent, PositiveDecimal, Record

BrokerOrderID = Annotated[str, StringConstraints(pattern=r"\S")]


class BrokerLimitOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: BrokerOrderID
    symbol: str
    side: Literal["buy", "sell"]
    order_type: Literal["limit"]
    quantity: PositiveDecimal
    limit_price: PositiveDecimal
    client_order_id: BrokerOrderID | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    filled_quantity: NonnegativeDecimal | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class OrderUpdate(Record):
    event_id: str
    client_order_id: str
    action: Literal["activate", "cancel", "reject"]
    broker_order: BrokerLimitOrder | None = Field(
        default=None, exclude_if=lambda order: order is None
    )

    @property
    def binds_broker_order(self) -> bool:
        return self.action in {"activate", "reject"} and self.broker_order is not None


class OrderStateConflict(ValueError):
    """Conflicting receipts for a broker-bound order."""


class OrderRejectionConflict(OrderStateConflict):
    """Conflicting evidence about whether a broker rejected an instruction."""


@dataclass(frozen=True)
class OrderState:
    intent: OrderIntent
    remaining: Decimal
    status: Literal[
        "planned", "open", "filled", "cancelled", "rejected", "cash_denied", "sales_pending"
    ]
    active_at: datetime | None = None
    last_fill_at: datetime | None = None
    cancelled_at: datetime | None = None
    broker_order_id: str | None = None
    cancellation_filled_quantity: Decimal | None = None

    @property
    def reserved_cash(self) -> Decimal:
        if self.status == "open" and self.intent.side == "buy":
            return self.remaining * self.intent.price_constraint
        return Decimal(0)

    @property
    def cancellation_fills_incomplete(self) -> bool:
        reported = self.cancellation_filled_quantity
        return reported is not None and self.intent.quantity - self.remaining < reported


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
        or broker.client_order_id not in (None, intent.client_order_id)
    ):
        raise ValueError("Broker order terms disagree with the saved instruction")
    if event.action == "reject":
        if (
            broker is None
            or broker.client_order_id != intent.client_order_id
            or broker.filled_quantity != 0
        ):
            raise ValueError("Rejection requires the exact broker client ID and zero filled shares")
        if state.status == "planned":
            return replace(state, status="rejected", broker_order_id=broker.order_id)
        if state.status == "rejected" and broker.order_id == state.broker_order_id:
            return state
        raise OrderRejectionConflict("Broker rejection contradicts the saved order status")
    if (
        state.status == "rejected"
        and broker is not None
        and (
            broker.order_id == state.broker_order_id
            or broker.client_order_id == intent.client_order_id
        )
    ):
        raise OrderRejectionConflict("Broker update contradicts the saved order rejection")
    if event.action == "cancel":
        reported = broker.filled_quantity if broker is not None else None
        updates_fill_total = (
            broker is not None
            and broker.order_id == state.broker_order_id
            and event.event_time == state.cancelled_at
            and reported is not None
            and reported != state.cancellation_filled_quantity
        )
        if not updates_fill_total and (
            state.status != "open" or event.event_time < (state.last_fill_at or state.active_at)
        ):
            raise ValueError("Cancellation requires an active instruction")
        if broker is not None and broker.order_id != state.broker_order_id:
            raise ValueError("Cancellation broker order ID disagrees with the saved binding")
        if reported is not None and (
            (updates_fill_total and state.cancellation_filled_quantity is not None)
            or reported != reported.to_integral_value()
            or not intent.quantity - state.remaining <= reported <= intent.quantity
        ):
            raise OrderStateConflict("Cancellation filled quantity contradicts the saved order")
        return replace(
            state,
            status=state.status if updates_fill_total else "cancelled",
            cancelled_at=event.event_time,
            cancellation_filled_quantity=reported,
        )
    if (
        broker is not None
        and broker.client_order_id == intent.client_order_id
        and state.broker_order_id is not None
        and broker.order_id != state.broker_order_id
    ):
        raise OrderStateConflict("Multiple broker order IDs for the saved client instruction")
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
    if state.status == "rejected" and event.symbol == intent.symbol:
        raise OrderRejectionConflict("Broker fill contradicts the saved order rejection")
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
    reported = state.cancellation_filled_quantity
    if reported is not None and intent.quantity - remaining > reported:
        raise OrderStateConflict("Cancellation filled quantity contradicts the broker fill")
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
            if event.binds_broker_order and state.broker_order_id is not None:
                prior = broker_bindings.setdefault(state.broker_order_id, name)
                if prior != name:
                    raise ValueError("Broker order ID is already bound to an instruction")
        orders[name] = state
        seen[identifier] = event
        previous = event.available_at
    return wallet, tuple(orders.values()), tuple(fills)
