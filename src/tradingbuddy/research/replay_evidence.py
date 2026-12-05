"""Check a saved minute execution trace using only the bytes in the report."""

from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ValidationError

from buddycore.contracts import (
    Fill,
    MarketObservation,
    NonnegativeDecimal,
    OrderIntent,
    PositiveDecimal,
    UTCDateTime,
)
from buddycore.execution.sim import MinuteExecutionStatus, SubsequentMinuteSimulator
from tradingbuddy.evaluation import (
    ARMS,
    EXECUTION_EVIDENCE_SCHEMA,
    PRIMARY,
    SCENARIOS,
    TREND_ARMS,
    replay_fill_row,
)
from tradingbuddy.features import MINUTE
from tradingbuddy.strategies.mandate import Arm, sell_fee
from tradingbuddy.strategies.replay import ExitReason, Hypothesis, execution_minute

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class SavedAttempt(BaseModel):
    intent: OrderIntent
    execution_start: UTCDateTime
    checked_at: UTCDateTime
    status: MinuteExecutionStatus | Literal["session_ended_before_execution"]
    observation: MarketObservation | None
    fill_id: Digest | None


class SavedExit(BaseModel):
    at: UTCDateTime
    reason: ExitReason | Literal["protective_exit"]
    entry_fill_id: Digest
    exit_order_id: str
    stop_price: PositiveDecimal | None
    stop_observation: MarketObservation | None


class ScenarioEvidence(BaseModel):
    attempts: list[SavedAttempt]
    exits: list[SavedExit]
    fills: list[Fill]


class SavedEvent(BaseModel):
    at: UTCDateTime
    reason: str


class SavedScenario(BaseModel):
    hypothesis: Hypothesis | None
    arm: Arm
    profit_stop: bool
    slippage_bps_per_side: int
    primary: bool
    events: list[SavedEvent]
    fills: list[dict]
    execution_evidence: ScenarioEvidence

    def identity(self) -> tuple[Hypothesis | None, Arm, bool, int]:
        return self.hypothesis, self.arm, self.profit_stop, self.slippage_bps_per_side


class EvidenceHeader(BaseModel):
    schema_id: str = Field(alias="schema")
    implementation: Literal["minute-mandate-v1"]
    snapshot_manifest_sha256: Digest


class SavedReport(BaseModel):
    split: Literal["exploration", "validation"]
    registration: Literal["v0.1.0", "v1-slower-trend-challenger"]
    snapshot_checksum: Digest
    experiment_sha256: Digest
    risk_sha256: Digest
    spread_bps: NonnegativeDecimal
    execution_evidence: EvidenceHeader
    scenarios: list[SavedScenario]


def _check_source(observation: MarketObservation, intent: OrderIntent, cutoff: datetime) -> None:
    if (
        observation.feed != "sip"
        or observation.adjustment != "raw"
        or observation.symbol != intent.symbol
        or observation.session_date != intent.session_date
        or observation.bar is None
        or observation.bar.end - observation.bar.start != MINUTE
        or observation.available_at > cutoff
        or (observation.received_time is not None and observation.received_time > cutoff)
    ):
        raise ValueError("source observation is incompatible with the intent or cutoff")


def _check_attempt(
    attempt: SavedAttempt, fill: Fill | None, simulator: SubsequentMinuteSimulator
) -> None:
    intent = attempt.intent
    start = execution_minute(intent.available_at, additional_delay=timedelta(0))
    if (
        intent.mode != "replay"
        or intent.order_type != "market"
        or intent.symbol != "XLF"
        or intent.session_date is None
        or attempt.execution_start != start
        or intent.submission_deadline != start + 2 * MINUTE
        or (attempt.fill_id is None) != (fill is None)
    ):
        raise ValueError("attempt does not match the recorded fill or execution minute")
    if attempt.status == "session_ended_before_execution":
        if (
            not intent.available_at <= attempt.checked_at < start + MINUTE
            or attempt.observation is not None
            or fill is not None
        ):
            raise ValueError("session-end attempt contains execution evidence")
        return
    if attempt.checked_at != start + MINUTE:
        raise ValueError("attempt was checked outside its designated minute")
    if attempt.observation is not None:
        _check_source(attempt.observation, intent, attempt.checked_at)
    fees = Decimal(0)
    if fill is not None and intent.side == "sell":
        fees = sell_fee(fill.price, int(fill.quantity))
    reproduced = simulator.evaluate(
        intent, attempt.observation, as_of=attempt.checked_at, fees=fees, execution_start=start
    )
    if reproduced.status != attempt.status or reproduced.fill != fill:
        raise ValueError("saved attempt or fill differs from its execution evidence")


def _check_exit(exit_event: SavedExit, buy: Fill, sale: OrderIntent) -> None:
    if not (
        buy.available_at <= sale.available_at == exit_event.at
        and buy.symbol == sale.symbol
        and buy.session_date == sale.session_date
        and buy.quantity == sale.quantity
    ):
        raise ValueError("exit does not match its entry fill or sell intent")
    source = exit_event.stop_observation
    if exit_event.reason == "stop":
        if source is None or source.bar is None or exit_event.stop_price is None:
            raise ValueError("stop exit lacks its threshold or observation")
        _check_source(source, sale, exit_event.at)
        if source.bar.start < buy.available_at or source.bar.low > exit_event.stop_price:
            raise ValueError("stop observation does not establish a post-entry breach")
    elif source is not None or exit_event.stop_price is not None:
        raise ValueError("exit carries stop evidence for another reason")


def _verify_scenario(scenario: SavedScenario, spread: Decimal) -> None:
    evidence = scenario.execution_evidence
    fills = {fill.fill_id: fill for fill in evidence.fills}
    attempts = {attempt.intent.client_order_id: attempt for attempt in evidence.attempts}
    exits = {exit_event.exit_order_id: exit_event for exit_event in evidence.exits}
    if (len(fills), len(attempts), len(exits)) != (
        len(evidence.fills),
        len(evidence.attempts),
        len(evidence.exits),
    ):
        raise ValueError("duplicate fill, attempt, or exit identifier")
    if scenario.arm == "cash" and (attempts or exits or fills):
        raise ValueError("cash scenario contains execution evidence")
    simulator = SubsequentMinuteSimulator(
        spread_bps=spread, slippage_bps=Decimal(scenario.slippage_bps_per_side)
    )
    reproduced_fills = []
    for attempt in evidence.attempts:
        fill = fills.get(attempt.fill_id) if attempt.fill_id else None
        _check_attempt(attempt, fill, simulator)
        if fill is not None:
            reproduced_fills.append(fill.fill_id)
    if reproduced_fills != list(fills):
        raise ValueError("ledger fills do not match the ordered attempts")
    sales = {
        key: attempt.intent for key, attempt in attempts.items() if attempt.intent.side == "sell"
    }
    if sales.keys() != exits.keys():
        raise ValueError("sell attempts and exit decisions do not match")
    if len({event.entry_fill_id for event in exits.values()}) != len(exits):
        raise ValueError("multiple exits reference the same entry fill")
    for order_id, exit_event in exits.items():
        buy = fills.get(exit_event.entry_fill_id)
        if buy is None or attempts[buy.broker_order_id].intent.side != "buy":
            raise ValueError("exit points to a missing or non-buy entry fill")
        _check_exit(exit_event, buy, sales[order_id])
    summary_fills = [
        replay_fill_row(attempts[fill.broker_order_id].intent, fill) for fill in evidence.fills
    ]
    if scenario.fills != summary_fills:
        raise ValueError("report fill list does not match its evidence")
    reasons = {"stop", "horizon", "flatten", "protective_exit"}
    if [(event.at, event.reason) for event in scenario.events if event.reason in reasons] != [
        (event.at, event.reason) for event in evidence.exits
    ]:
        raise ValueError("report exit list does not match its evidence")


def verify_execution_evidence(raw: bytes, *, split: str) -> dict:
    """Verify the recorded attempts, fill links, and stop cutoffs without a strategy run."""
    try:
        report = SavedReport.model_validate_json(raw)
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
        where = ".".join(map(str, issue["loc"])) or "report"
        raise ValueError(f"invalid execution evidence at {where}: {issue['msg']}") from None
    if report.split != split or report.execution_evidence.schema_id != EXECUTION_EVIDENCE_SCHEMA:
        raise ValueError("execution evidence split or schema does not match")
    arms = TREND_ARMS if report.registration == "v1-slower-trend-challenger" else ARMS
    expected = {
        (hypothesis if arm in ("strategy", "random") else None, arm, profit_stop, slippage)
        for hypothesis, arm, profit_stop in arms
        for slippage in SCENARIOS
    }
    if (
        len(report.scenarios) != len(expected)
        or {row.identity() for row in report.scenarios} != expected
    ):
        raise ValueError("execution evidence scenario matrix does not match its registration")
    for scenario in report.scenarios:
        try:
            if scenario.primary != (scenario.slippage_bps_per_side == PRIMARY):
                raise ValueError("primary scenario flag does not match its slippage")
            _verify_scenario(scenario, report.spread_bps)
        except ValueError as error:
            raise ValueError(f"scenario {scenario.identity()}: {error}") from error
    return {
        "scope": "saved_execution_evidence",
        "split": report.split,
        "report_sha256": sha256(raw).hexdigest(),
        "snapshot_manifest_sha256": report.execution_evidence.snapshot_manifest_sha256,
        "scenarios_verified": len(report.scenarios),
        "attempts_verified": sum(len(row.execution_evidence.attempts) for row in report.scenarios),
        "exits_verified": sum(len(row.execution_evidence.exits) for row in report.scenarios),
        "fills_verified": sum(len(row.execution_evidence.fills) for row in report.scenarios),
    }
