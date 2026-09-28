"""Shared event schemas only: no accounting, signals, or execution logic."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return value.astimezone(UTC)


UTCDateTime = Annotated[datetime, AfterValidator(utc)]
PositiveDecimal = Annotated[Decimal, Field(gt=0)]
NonnegativeDecimal = Annotated[Decimal, Field(ge=0)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    event_time: UTCDateTime
    available_at: UTCDateTime
    session_date: date | None = None

    @model_validator(mode="after")
    def ordered_times(self) -> "Record":
        if self.available_at < self.event_time:
            raise ValueError("available_at cannot precede event_time")
        return self


class Bar(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    start: UTCDateTime
    end: UTCDateTime
    open: PositiveDecimal
    high: PositiveDecimal
    low: PositiveDecimal
    close: PositiveDecimal
    volume: NonnegativeDecimal

    @model_validator(mode="after")
    def consistent(self) -> "Bar":
        if self.end <= self.start:
            raise ValueError("bar end must follow start")
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("inconsistent OHLC")
        return self


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    timestamp: UTCDateTime
    bid: PositiveDecimal
    ask: PositiveDecimal
    bid_size: NonnegativeDecimal | None = None
    ask_size: NonnegativeDecimal | None = None

    @model_validator(mode="after")
    def uncrossed(self) -> "Quote":
        if self.bid > self.ask:
            raise ValueError("crossed quote")
        return self


class MarketObservation(Record):
    record_type: Literal["market_observation"] = "market_observation"
    instrument_id: str
    symbol: str
    feed: str
    exchange_timestamp: UTCDateTime
    received_time: UTCDateTime | None
    retrieval_time: UTCDateTime
    availability_basis: Literal["observed_receipt", "historical_bar_end_assumption"]
    vendor_response_hash: str
    adjustment: str
    bar: Bar | None = None
    quote: Quote | None = None

    @model_validator(mode="after")
    def payload(self) -> "MarketObservation":
        if (self.bar is None) == (self.quote is None):
            raise ValueError("exactly one of bar or quote required")
        if self.bar and self.available_at < self.bar.end:
            raise ValueError("bar unavailable until completed")
        if self.availability_basis == "observed_receipt":
            if self.received_time is None or self.available_at < self.received_time:
                raise ValueError("observed availability requires prior receipt")
        elif self.bar is None:
            raise ValueError("bar-end assumption requires a bar")
        return self


class Decision(Record):
    record_type: Literal["decision"] = "decision"
    decision_id: str
    as_of: UTCDateTime
    run_id: str
    strategy_version: str
    code_version: str
    config_version: str
    visible_data_cutoff: UTCDateTime
    visible_data_hash: str
    features: dict[str, Any]
    hypothesis_id: str
    proposed_side: Literal["buy", "sell", "none"]
    proposed_notional: NonnegativeDecimal | None
    proposed_limit: PositiveDecimal | None
    proposed_expiry: UTCDateTime | None
    no_trade_reason: str | None

    @model_validator(mode="after")
    def visibility(self) -> "Decision":
        if self.visible_data_cutoff > self.as_of:
            raise ValueError("visible data cutoff is in the future")
        return self


class RiskResult(Record):
    record_type: Literal["risk_result"] = "risk_result"
    risk_id: str
    decision_id: str
    policy_version: str
    checks: dict[str, bool]
    values: dict[str, Any]
    outcome: Literal["allowed", "denied", "downsized"]
    broker_cash_exposure_snapshot: dict[str, Any]
    reason: str


class OrderIntent(Record):
    record_type: Literal["order_intent"] = "order_intent"
    client_order_id: str
    decision_id: str
    risk_id: str
    mode: Literal["replay", "paper", "live"]
    symbol: str
    side: Literal["buy", "sell"]
    notional: PositiveDecimal | None
    quantity: PositiveDecimal | None
    order_type: Literal["market", "limit", "stop", "stop_limit"]
    price_constraint: PositiveDecimal | None
    status: str
    submission_deadline: UTCDateTime

    @model_validator(mode="after")
    def sized(self) -> "OrderIntent":
        if self.notional is None and self.quantity is None:
            raise ValueError("quantity or notional required")
        return self


class BrokerOrderEvent(Record):
    record_type: Literal["broker_order_event"] = "broker_order_event"
    broker_order_id: str
    client_order_id: str
    broker_timestamp: UTCDateTime
    received_time: UTCDateTime
    status: Literal["accepted", "rejected", "partial", "filled", "cancelled"]
    raw_event: dict[str, Any]
    sequence: int | None


class Fill(Record):
    record_type: Literal["fill"] = "fill"
    fill_id: str
    broker_order_id: str
    symbol: str
    quantity: PositiveDecimal
    price: PositiveDecimal
    fees: NonnegativeDecimal
    quote_at_decision: Quote | None
    quote_at_submission: Quote | None
    quote_at_fill: Quote | None
    slippage: Decimal | None
    remaining_quantity: NonnegativeDecimal


class PortfolioSnapshot(Record):
    record_type: Literal["portfolio_snapshot"] = "portfolio_snapshot"
    snapshot_id: str
    settled_cash: Decimal
    unsettled_cash: Decimal
    reserved_cash: NonnegativeDecimal
    positions: dict[str, Decimal]
    realized_pnl: Decimal | None
    unrealized_pnl: Decimal | None
    mark_source: str | None
    mark_age_seconds: float | None = Field(ge=0)
    peak_equity: Decimal | None
    kill_state: str


class DateRange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self) -> "DateRange":
        if self.end < self.start:
            raise ValueError("reversed date range")
        return self


class Experiment(Record):
    record_type: Literal["experiment"] = "experiment"
    experiment_id: str
    hypothesis: str
    symbol_universe: list[str]
    start: UTCDateTime | None
    end: UTCDateTime | None
    training: DateRange | None
    validation: DateRange | None
    holdout: DateRange | None
    code_commit: str
    dataset_hashes: dict[str, str]
    feed_hashes: dict[str, str]
    parameter_attempts: list[dict[str, Any]]
    cost_model: dict[str, Any]
    latency_model: dict[str, Any]
    metrics: dict[str, Any]  # Schema only; collection never populates performance metrics.
