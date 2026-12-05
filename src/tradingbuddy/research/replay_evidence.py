"""Check a saved minute execution trace using only the bytes in the report."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ValidationError

from buddycore.contracts import (
    Bar,
    Fill,
    MarketObservation,
    NonnegativeDecimal,
    OrderIntent,
    PositiveDecimal,
    UTCDateTime,
    utc,
)
from buddycore.execution.sim import MinuteExecutionStatus, SubsequentMinuteSimulator
from tradingbuddy.data.calendar import schedule
from tradingbuddy.evaluation import (
    ARMS,
    ENTRY_EVIDENCE_SCHEMA,
    EXECUTION_EVIDENCE_SCHEMA,
    PRIMARY,
    SCENARIOS,
    TREND_ARMS,
    entry_inputs_digest,
    observation_digest,
    replay_fill_row,
)
from tradingbuddy.features import MINUTE, TracedMinutes
from tradingbuddy.strategies.mandate import Arm, control_stop, entry_price_cap, sell_fee
from tradingbuddy.strategies.replay import (
    ExitReason,
    Hypothesis,
    entry_minute,
    execution_minute,
    strategy_stop,
)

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


class SavedEntry(BaseModel):
    order_id: str
    stop_price: PositiveDecimal
    observation_ids: list[Digest]
    inputs_sha256: Digest


class ScenarioEvidence(BaseModel):
    entries: list[SavedEntry] | None = None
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
    entry_observations: dict[Digest, MarketObservation] | None = None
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


@lru_cache(maxsize=512)
def _session_times(session: date) -> tuple[datetime, datetime]:
    grid = schedule(session.isoformat(), session.isoformat())
    if grid.empty:
        raise ValueError("entry evidence does not belong to an exchange session")
    hours = grid.iloc[0]
    return utc(hours["open"]), utc(hours["close"])


def _check_entry(
    entry: SavedEntry,
    intent: OrderIntent,
    scenario: SavedScenario,
    sources: dict[str, MarketObservation],
) -> None:
    if entry_inputs_digest(entry.observation_ids) != entry.inputs_sha256:
        raise ValueError("entry input hash does not match its observation references")
    if intent.session_date is None:
        raise ValueError("entry evidence lacks a session date")
    opening, closing = _session_times(intent.session_date)
    cutoff = intent.available_at
    hypothesis = scenario.hypothesis or "H1"
    identity = f"{scenario.arm}:{hypothesis}:{intent.symbol}:{cutoff.isoformat()}:buy"
    if intent.client_order_id != identity or not entry_minute(opening, closing, cutoff):
        raise ValueError("entry intent does not match its scenario or session window")
    minutes: dict[datetime, Bar] = {}
    for digest in entry.observation_ids:
        source = sources.get(digest)
        if source is None or source.bar is None:
            raise ValueError("entry refers to a missing source bar")
        _check_source(source, intent, cutoff)
        start = source.bar.start
        if start < opening or (start - opening) % MINUTE or start in minutes:
            raise ValueError("entry input is an unaligned or duplicate minute")
        minutes[start] = source.bar
    if list(minutes) != sorted(minutes):
        raise ValueError("entry inputs are outside chronological order")
    trace = TracedMinutes(minutes)
    current = trace.get(cutoff - MINUTE)
    if (
        current is None
        or not current.volume
        or entry_price_cap(current.close) != intent.price_constraint
    ):
        raise ValueError("entry evidence does not reproduce the purchase cap")
    if scenario.arm == "strategy":
        stop = strategy_stop(hypothesis, trace, opening=opening, cutoff=cutoff)
    else:
        stop = control_stop(
            scenario.arm, hypothesis, trace, cutoff=cutoff, opening=opening, closing=closing
        )
    if stop != entry.stop_price or trace.accessed != set(minutes):
        raise ValueError("entry evidence does not reproduce the stop and its exact inputs")


def _verify_scenario(
    scenario: SavedScenario, spread: Decimal, sources: dict[str, MarketObservation] | None
) -> None:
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
    entries = {}
    if sources is not None:
        if evidence.entries is None:
            raise ValueError("scenario lacks entry evidence")
        entries = {entry.order_id: entry for entry in evidence.entries}
        buys = {key: item.intent for key, item in attempts.items() if item.intent.side == "buy"}
        if entries.keys() != buys.keys() or len(entries) != len(evidence.entries):
            raise ValueError("entry evidence does not match the buy attempts")
        for order_id, entry in entries.items():
            _check_entry(entry, buys[order_id], scenario, sources)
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
        if sources is not None and exit_event.reason == "stop":
            if exit_event.stop_price != entries[buy.broker_order_id].stop_price:
                raise ValueError("recorded exit threshold differs from the entry stop")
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
    schema = report.execution_evidence.schema_id
    if report.split != split or schema not in (EXECUTION_EVIDENCE_SCHEMA, ENTRY_EVIDENCE_SCHEMA):
        raise ValueError("execution evidence split or schema does not match")
    sources = report.entry_observations if schema == ENTRY_EVIDENCE_SCHEMA else None
    if schema == ENTRY_EVIDENCE_SCHEMA:
        if sources is None or any(
            digest != observation_digest(source.model_dump(mode="json"))
            for digest, source in sources.items()
        ):
            raise ValueError("entry source catalog is missing or has an invalid observation hash")
    elif report.entry_observations is not None or any(
        row.execution_evidence.entries is not None for row in report.scenarios
    ):
        raise ValueError("legacy evidence uses fields from the entry evidence schema")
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
            _verify_scenario(scenario, report.spread_bps, sources)
        except ValueError as error:
            raise ValueError(f"scenario {scenario.identity()}: {error}") from error
    receipt = {
        "scope": "saved_execution_evidence",
        "split": report.split,
        "report_sha256": sha256(raw).hexdigest(),
        "snapshot_manifest_sha256": report.execution_evidence.snapshot_manifest_sha256,
        "scenarios_verified": len(report.scenarios),
        "attempts_verified": sum(len(row.execution_evidence.attempts) for row in report.scenarios),
        "exits_verified": sum(len(row.execution_evidence.exits) for row in report.scenarios),
        "fills_verified": sum(len(row.execution_evidence.fills) for row in report.scenarios),
    }
    if sources is not None:
        entries = [
            entry for row in report.scenarios for entry in row.execution_evidence.entries or ()
        ]
        if sources.keys() != {digest for entry in entries for digest in entry.observation_ids}:
            raise ValueError("entry source catalog contains unused observations")
        receipt["entries_verified"] = len(entries)
    return receipt
