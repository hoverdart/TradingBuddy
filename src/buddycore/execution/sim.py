"""Conservative market fills using later, visible quote or minute evidence."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Literal

from buddycore.contracts import Fill, MarketObservation, OrderIntent, utc


class SubsequentQuoteSimulator:
    """Fill using a later raw quote with consistent exchange and receipt times."""

    def fill(
        self,
        intent: OrderIntent,
        observation: MarketObservation,
        *,
        as_of: datetime,
        fees: Decimal,
    ) -> Fill | None:
        cutoff = utc(as_of)
        if intent.mode != "replay" or intent.order_type != "market":
            raise ValueError("only offline market intents are supported")
        quantity = intent.quantity
        if quantity is None or quantity != quantity.to_integral_value():
            raise ValueError("an explicit whole-share quantity is required")
        if not fees.is_finite() or fees < 0:
            raise ValueError("finite nonnegative fees are required")
        quote = observation.quote
        received_at = observation.received_time
        if (
            quote is None
            or observation.symbol != intent.symbol
            or observation.session_date is None
            or observation.session_date != intent.session_date
            or observation.adjustment != "raw"
            or observation.availability_basis != "observed_receipt"
            or quote.timestamp != observation.event_time
            or quote.timestamp != observation.exchange_timestamp
            or received_at is None
        ):
            return None
        if not (
            intent.available_at
            < quote.timestamp
            <= received_at
            <= observation.available_at
            <= cutoff
            < intent.submission_deadline
        ):
            return None
        price, size = (
            (quote.ask, quote.ask_size) if intent.side == "buy" else (quote.bid, quote.bid_size)
        )
        if size is None or size < quantity:
            return None
        if intent.price_constraint is not None and (
            (intent.side == "buy" and price > intent.price_constraint)
            or (intent.side == "sell" and price < intent.price_constraint)
        ):
            return None
        return Fill(
            fill_id=sha256(intent.client_order_id.encode()).hexdigest(),
            broker_order_id=intent.client_order_id,
            symbol=intent.symbol,
            quantity=quantity,
            price=price,
            fees=fees,
            quote_at_decision=None,
            quote_at_submission=None,
            quote_at_fill=quote,
            slippage=None,
            remaining_quantity=Decimal(0),
            event_time=cutoff,
            available_at=cutoff,
            session_date=observation.session_date,
        )


MinuteExecutionStatus = Literal[
    "filled",
    "execution_bar_unavailable",
    "invalid_execution_bar",
    "zero_volume",
    "outside_intent_window",
    "price_constraint",
]


@dataclass(frozen=True)
class MinuteExecution:
    status: MinuteExecutionStatus
    observation: MarketObservation | None
    fill: Fill | None = None


class SubsequentMinuteSimulator:
    """Fill at the adverse bound of one designated, completed minute."""

    def __init__(self, *, spread_bps: Decimal, slippage_bps: Decimal) -> None:
        if any(not value.is_finite() or value < 0 for value in (spread_bps, slippage_bps)):
            raise ValueError("finite nonnegative spread and slippage required")
        self._cost_fraction = (spread_bps / 2 + slippage_bps) / Decimal(10_000)
        if self._cost_fraction >= 1:
            raise ValueError("execution cost must be less than the reference price")

    def fill(
        self,
        intent: OrderIntent,
        observation: MarketObservation,
        *,
        as_of: datetime,
        fees: Decimal,
        execution_start: datetime,
    ) -> Fill | None:
        return self.evaluate(
            intent, observation, as_of=as_of, fees=fees, execution_start=execution_start
        ).fill

    def evaluate(
        self,
        intent: OrderIntent,
        observation: MarketObservation | None,
        *,
        as_of: datetime,
        fees: Decimal,
        execution_start: datetime,
    ) -> MinuteExecution:
        cutoff = utc(as_of)
        expected = utc(execution_start)
        quantity = intent.quantity
        if intent.mode != "replay" or intent.order_type != "market":
            raise ValueError("only offline market intents are supported")
        if quantity is None or quantity != quantity.to_integral_value():
            raise ValueError("an explicit whole-share quantity is required")
        if not fees.is_finite() or fees < 0:
            raise ValueError("finite nonnegative fees are required")
        if (
            observation is None
            or observation.available_at > cutoff
            or (observation.received_time is not None and observation.received_time > cutoff)
        ):
            return MinuteExecution("execution_bar_unavailable", None)
        bar = observation.bar
        if (
            bar is None
            or observation.symbol != intent.symbol
            or observation.session_date is None
            or observation.session_date != intent.session_date
            or observation.adjustment != "raw"
            or bar.end - bar.start != timedelta(minutes=1)
            or bar.start != expected
            or expected.second
            or expected.microsecond
            or getattr(expected, "nanosecond", 0)
            or observation.event_time != expected
            or observation.exchange_timestamp != expected
            or observation.available_at < bar.end
            or (
                observation.availability_basis == "observed_receipt"
                and (
                    observation.received_time is None
                    or not bar.end <= observation.received_time <= observation.available_at
                )
            )
        ):
            return MinuteExecution("invalid_execution_bar", observation)
        if not (
            intent.available_at < expected and observation.available_at < intent.submission_deadline
        ):
            return MinuteExecution("outside_intent_window", observation)
        if bar.volume == 0:
            return MinuteExecution("zero_volume", observation)
        if intent.side == "buy":
            price = bar.high * (1 + self._cost_fraction)
            if intent.price_constraint is None or price > intent.price_constraint:
                return MinuteExecution("price_constraint", observation)
        else:
            price = bar.low * (1 - self._cost_fraction)
            if intent.price_constraint is not None and price < intent.price_constraint:
                return MinuteExecution("price_constraint", observation)
        fill = Fill(
            fill_id=sha256(intent.client_order_id.encode()).hexdigest(),
            broker_order_id=intent.client_order_id,
            symbol=intent.symbol,
            quantity=quantity,
            price=price,
            fees=fees,
            quote_at_decision=None,
            quote_at_submission=None,
            quote_at_fill=None,
            slippage=None,
            remaining_quantity=Decimal(0),
            event_time=observation.available_at,
            available_at=observation.available_at,
            session_date=observation.session_date,
        )
        return MinuteExecution("filled", observation, fill)
