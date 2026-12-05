"""Conservative market fills using a later, visible, observed quote."""

from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from buddycore.contracts import Fill, MarketObservation, OrderIntent, utc


class SubsequentQuoteSimulator:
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
        if (
            quote is None
            or observation.symbol != intent.symbol
            or observation.session_date is None
            or observation.session_date != intent.session_date
            or quote.timestamp != observation.event_time
            or not intent.available_at < quote.timestamp <= observation.available_at <= cutoff
            or cutoff >= intent.submission_deadline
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
        cutoff = utc(as_of)
        expected = utc(execution_start)
        quantity = intent.quantity
        if intent.mode != "replay" or intent.order_type != "market":
            raise ValueError("only offline market intents are supported")
        if quantity is None or quantity != quantity.to_integral_value():
            raise ValueError("an explicit whole-share quantity is required")
        if not fees.is_finite() or fees < 0:
            raise ValueError("finite nonnegative fees are required")
        bar = observation.bar
        if (
            bar is None
            or observation.symbol != intent.symbol
            or observation.session_date is None
            or observation.session_date != intent.session_date
            or observation.adjustment != "raw"
            or bar.volume == 0
            or bar.end - bar.start != timedelta(minutes=1)
            or bar.start != expected
            or not intent.available_at < expected
            or not bar.end <= observation.available_at <= cutoff
            or not observation.available_at < intent.submission_deadline
        ):
            return None
        if intent.side == "buy":
            price = bar.high * (1 + self._cost_fraction)
            if intent.price_constraint is None or price > intent.price_constraint:
                return None
        else:
            price = bar.low * (1 - self._cost_fraction)
            if intent.price_constraint is not None and price < intent.price_constraint:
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
            quote_at_fill=None,
            slippage=None,
            remaining_quantity=Decimal(0),
            event_time=observation.available_at,
            available_at=observation.available_at,
            session_date=observation.session_date,
        )
