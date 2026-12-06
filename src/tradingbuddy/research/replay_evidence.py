"""Check a saved minute execution trace and optionally verify its approved sources."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, ValidationError

from buddycore.accounting import CashAccount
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
from buddycore.ledger import FillLedger
from buddycore.risk import size_entry
from tradingbuddy.data.approved_replay import HISTORICAL_BAR_AVAILABILITY
from tradingbuddy.data.calendar import schedule
from tradingbuddy.evaluation import (
    ARMS,
    ENTRY_EVIDENCE_SCHEMA,
    EXECUTION_EVIDENCE_SCHEMA,
    PRIMARY,
    SCENARIOS,
    SIZING_EVIDENCE_SCHEMA,
    TREND_ARMS,
    EntrySources,
    entry_inputs_digest,
    infrastructure_sensitivity,
    load_approved_replay_inputs,
    observation_digest,
    replay_fill_row,
)
from tradingbuddy.features import MINUTE, TracedMinutes
from tradingbuddy.research.replay_decision_evidence import EntryExplanation, verify_decision_policy
from tradingbuddy.research.replay_fill_trace import FillTraceRequest, project_verified_fill
from tradingbuddy.research.replay_wash_sale_evidence import replay_wash_sale_flags
from tradingbuddy.strategies.mandate import (
    CENT,
    Arm,
    cash_equity,
    control_stop,
    entry_price_cap,
    sell_fee,
)
from tradingbuddy.strategies.replay import (
    EASTERN,
    ExitReason,
    Hypothesis,
    entry_minute,
    execution_minute,
    strategy_stop,
)
from tradingbuddy.strategies.replay_sizing import (
    STARTING_CASH,
    mandate_entry_limits,
    replay_entry_request,
)

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[int, Field(strict=True, ge=0)]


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


class SavedEntryInputs(BaseModel):
    stop_price: PositiveDecimal
    observation_ids: list[Digest]
    inputs_sha256: Digest


class SavedEntry(SavedEntryInputs):
    order_id: str


class SavedRejection(SavedEntryInputs):
    at: UTCDateTime
    session_date: date
    reason: Literal["budget", "invalid_stop"]


class ScenarioEvidence(BaseModel):
    entries: list[SavedEntry] | None = None
    rejections: list[SavedRejection] | None = None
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
    sessions_processed: int | None = Field(default=None, strict=True, gt=0)
    halted: StrictBool | None = None
    unresolved_position: StrictBool | None = None
    buy_fills: Count
    sell_fills: Count
    closed_position_seconds: Count
    regulatory_fees: NonnegativeDecimal
    net_change_usd: Decimal | None
    net_change_after_fixed_window_data_cost_usd: Decimal | None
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
    infrastructure_baseline_usd: NonnegativeDecimal
    infrastructure_sensitivity_usd: NonnegativeDecimal
    execution_evidence: EvidenceHeader
    entry_observations: dict[Digest, MarketObservation] | None = None
    scenarios: list[SavedScenario]


def _check_source(
    observation: MarketObservation, symbol: str, session: date | None, cutoff: datetime
) -> None:
    bar = observation.bar
    if (
        observation.feed != "sip"
        or observation.adjustment != "raw"
        or observation.symbol != symbol
        or observation.instrument_id != symbol
        or observation.session_date != session
        or bar is None
        or observation.available_at > cutoff
    ):
        raise ValueError("source observation is incompatible with the intent or cutoff")
    if (
        bar.start != bar.start.replace(second=0, microsecond=0)
        or bar.end - bar.start != MINUTE
        or not bar.start == observation.event_time == observation.exchange_timestamp
        or bar.start.astimezone(EASTERN).date() != session
        or observation.available_at != bar.end
        or observation.availability_basis != HISTORICAL_BAR_AVAILABILITY
        or observation.received_time is not None
        or not bar.end <= observation.retrieval_time <= datetime.now(UTC)
    ):
        raise ValueError("source observation violates the historical bar clock")


def _check_attempt(
    attempt: SavedAttempt,
    fill: Fill | None,
    simulator: SubsequentMinuteSimulator,
    scenario: SavedScenario,
) -> None:
    intent = attempt.intent
    start = execution_minute(intent.available_at, additional_delay=timedelta(0))
    hypothesis = scenario.hypothesis or "H1"
    decision_clock = intent.available_at.isoformat()
    identity = f"{scenario.arm}:{hypothesis}:{intent.symbol}:{decision_clock}:{intent.side}"
    if (
        (intent.client_order_id, intent.decision_id, intent.risk_id) != (identity,) * 3
        or intent.event_time != intent.available_at
        or intent.status != "proposed"
        or intent.notional is not None
        or intent.quantity is None
        or intent.quantity != intent.quantity.to_integral_value()
        or (intent.price_constraint is None) != (intent.side == "sell")
    ):
        raise ValueError("saved intent metadata disagrees with its replay decision")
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
        _check_source(attempt.observation, intent.symbol, intent.session_date, attempt.checked_at)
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
        _check_source(source, sale.symbol, sale.session_date, exit_event.at)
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


def _entry_cap(
    entry: SavedEntryInputs,
    scenario: SavedScenario,
    sources: dict[str, MarketObservation],
    session: date,
    cutoff: datetime,
) -> Decimal:
    if entry_inputs_digest(entry.observation_ids) != entry.inputs_sha256:
        raise ValueError("entry input hash does not match its observation references")
    opening, closing = _session_times(session)
    hypothesis = scenario.hypothesis or "H1"
    if not opening <= cutoff <= closing or not entry_minute(opening, closing, cutoff):
        raise ValueError("entry intent does not match its scenario or session window")
    minutes: dict[datetime, Bar] = {}
    for digest in entry.observation_ids:
        source = sources.get(digest)
        if source is None or source.bar is None:
            raise ValueError("entry refers to a missing source bar")
        _check_source(source, "XLF", session, cutoff)
        start = source.bar.start
        if start < opening or (start - opening) % MINUTE or start in minutes:
            raise ValueError("entry input is an unaligned or duplicate minute")
        minutes[start] = source.bar
    if list(minutes) != sorted(minutes):
        raise ValueError("entry inputs are outside chronological order")
    trace = TracedMinutes(minutes)
    current = trace.get(cutoff - MINUTE)
    if current is None or not current.volume:
        raise ValueError("entry evidence does not reproduce the purchase cap")
    if scenario.arm == "strategy":
        stop = strategy_stop(hypothesis, trace, opening=opening, cutoff=cutoff)
    else:
        stop = control_stop(
            scenario.arm, hypothesis, trace, cutoff=cutoff, opening=opening, closing=closing
        )
    if stop != entry.stop_price or trace.accessed != set(minutes):
        raise ValueError("entry evidence does not reproduce the stop and its exact inputs")
    return entry_price_cap(current.close)


@dataclass(frozen=True)
class SizingCheck:
    at: datetime
    cap: Decimal
    stop: Decimal
    shares: Decimal | int
    rejection: str | None = None


def _check_entry(
    entry: SavedEntry,
    intent: OrderIntent,
    scenario: SavedScenario,
    sources: dict[str, MarketObservation],
) -> SizingCheck:
    cutoff = intent.available_at
    if intent.session_date is None:
        raise ValueError("entry intent does not match its scenario or session window")
    cap = _entry_cap(entry, scenario, sources, intent.session_date, cutoff)
    if cap != intent.price_constraint or intent.quantity is None:
        raise ValueError("entry evidence does not reproduce the purchase cap or lacks shares")
    return SizingCheck(cutoff, cap, entry.stop_price, intent.quantity)


def _check_sizing(
    checks: list[SizingCheck], fills: list[Fill], attempts: dict[str, SavedAttempt]
) -> CashAccount | None:
    by_time = {check.at: check for check in checks}
    if len(by_time) != len(checks):
        raise ValueError("duplicate entry sizing cutoff")
    fills_by_time = defaultdict(list)
    for fill in fills:
        fills_by_time[fill.available_at].append(fill)
    times = sorted(by_time.keys() | fills_by_time.keys())
    if not times:
        return None
    account = CashAccount(
        session_date=times[0].astimezone(EASTERN).date(), settled_cash=STARTING_CASH
    )
    ledger = FillLedger(account)
    limits = mandate_entry_limits(cash_equity(account))
    for cutoff in times:
        session = cutoff.astimezone(EASTERN).date()
        if session != account.session_date:
            if account.position is not None:
                raise ValueError("entry sizing ledger carries a position into another session")
            account = account.advance(session)
            limits = mandate_entry_limits(cash_equity(account))
        for fill in fills_by_time.get(cutoff, ()):
            if fill.session_date != session:
                raise ValueError("fill availability disagrees with its Eastern session")
            account = ledger.apply(attempts[fill.broker_order_id].intent, fill).account
        check = by_time.get(cutoff)
        if check is not None:
            if account.position is not None or check.cap <= 0:
                raise ValueError("sizing check requires a flat account and positive purchase cap")
            reproduced = size_entry(
                account, replay_entry_request(account, check.cap, check.stop), limits
            )
            if reproduced.shares != check.shares or (
                check.rejection is not None and reproduced.reason != check.rejection
            ):
                raise ValueError("entry shares or rejection differs from its settled-cash sizing")
    return account


def _check_account_summary(
    scenario: SavedScenario,
    account: CashAccount | None,
    fills: dict[str, Fill],
    sales: dict[str, OrderIntent],
    exits: dict[str, SavedExit],
    infrastructure: Decimal,
) -> None:
    buys, sells = [], []
    for fill in fills.values():
        (sells if fill.broker_order_id in sales else buys).append(fill)
    fees = sum((fill.fees for fill in fills.values()), Decimal(0))
    cash_flow = (
        sum((fill.quantity * fill.price for fill in sells), Decimal(0))
        - sum((fill.quantity * fill.price for fill in buys), Decimal(0))
        - fees
    )
    balance = STARTING_CASH if account is None else cash_equity(account)
    # The independent sum groups fills differently from the sequential Decimal ledger.
    if abs(balance - (STARTING_CASH + cash_flow)) >= CENT / 2:
        raise ValueError("settled cash and pending proceeds do not balance against verified fills")
    exposure = sum(
        (
            sale.available_at - fills[exits[sale.broker_order_id].entry_fill_id].available_at
            for sale in sells
        ),
        timedelta(),
    )
    unresolved = account is not None and account.position is not None
    if scenario.unresolved_position is not None and scenario.unresolved_position != unresolved:
        raise ValueError("saved unresolved position flag disagrees with the fill ledger")
    if unresolved and scenario.halted is False:
        raise ValueError("saved scenario with unresolved exposure must be halted")
    change = None if unresolved else balance - STARTING_CASH
    expected = {
        "buy_fills": len(buys),
        "sell_fills": len(sells),
        "closed_position_seconds": int(exposure.total_seconds()),
        "regulatory_fees": fees,
        "net_change_usd": change,
        "net_change_after_fixed_window_data_cost_usd": None
        if change is None
        else change - infrastructure,
    }
    for field, value in expected.items():
        if getattr(scenario, field) != value:
            raise ValueError(f"saved scenario {field} disagrees with the fill ledger")


def _verify_scenario(
    scenario: SavedScenario,
    spread: Decimal,
    infrastructure: Decimal,
    sources: dict[str, MarketObservation] | None,
    *,
    verify_sizing: bool,
) -> None:
    if verify_sizing:
        for name in ("sessions_processed", "halted", "unresolved_position"):
            if getattr(scenario, name) is None:
                raise ValueError(f"current evidence requires saved scenario {name}")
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
    if scenario.arm == "cash" and (attempts or exits or fills or evidence.rejections):
        raise ValueError("cash scenario contains execution evidence")
    entries = {}
    checks = []
    if sources is not None:
        if evidence.entries is None:
            raise ValueError("scenario lacks entry evidence")
        entries = {entry.order_id: entry for entry in evidence.entries}
        buys = {key: item.intent for key, item in attempts.items() if item.intent.side == "buy"}
        if entries.keys() != buys.keys() or len(entries) != len(evidence.entries):
            raise ValueError("entry evidence does not match the buy attempts")
        for order_id, entry in entries.items():
            checks.append(_check_entry(entry, buys[order_id], scenario, sources))
    if verify_sizing:
        if evidence.rejections is None or sources is None:
            raise ValueError("scenario lacks sizing rejection evidence")
        recorded = [
            (e.at, e.reason) for e in scenario.events if e.reason in {"budget", "invalid_stop"}
        ]
        if recorded != [(e.at, e.reason) for e in evidence.rejections]:
            raise ValueError("report sizing rejections do not match their evidence")
        for rejection in evidence.rejections:
            cap = _entry_cap(rejection, scenario, sources, rejection.session_date, rejection.at)
            checks.append(SizingCheck(rejection.at, cap, rejection.stop_price, 0, rejection.reason))
    elif evidence.rejections is not None:
        raise ValueError("legacy evidence uses fields from the sizing evidence schema")
    simulator = SubsequentMinuteSimulator(
        spread_bps=spread, slippage_bps=Decimal(scenario.slippage_bps_per_side)
    )
    reproduced_fills = []
    prior_clock = None
    for attempt in evidence.attempts:
        clock = attempt.checked_at, attempt.intent.available_at
        if prior_clock is not None and clock <= prior_clock:
            raise ValueError("saved execution attempts are out of decision and receipt order")
        prior_clock = clock
        fill = fills.get(attempt.fill_id) if attempt.fill_id else None
        _check_attempt(attempt, fill, simulator, scenario)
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
    account = _check_sizing(checks if verify_sizing else [], evidence.fills, attempts)
    _check_account_summary(scenario, account, fills, sales, exits, infrastructure)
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


def _check_approved_sources(
    report: SavedReport,
    *,
    wash_sale_as_of: datetime | None = None,
    entry_query: tuple[datetime, ...] = (),
    entry_timeline: bool = False,
) -> dict:
    inputs = load_approved_replay_inputs(report.split)
    explanation_day = entry_query[0].astimezone(EASTERN).date() if entry_query else None
    if explanation_day is not None:
        if explanation_day not in inputs.days:
            raise ValueError("entry explanation is outside the approved split")
        opening, closing = _session_times(explanation_day)
        if (
            not opening + MINUTE <= entry_query[0] <= entry_query[-1] <= closing
            or (entry_query[0] - opening) % MINUTE
        ):
            raise ValueError("entry explanation requires a completed regular-session minute cutoff")
    bindings = (
        (
            "implementation",
            report.execution_evidence.implementation,
            inputs.approval["implementation"],
        ),
        (
            "snapshot manifest",
            report.execution_evidence.snapshot_manifest_sha256,
            inputs.approval["snapshot_manifests"][report.split],
        ),
        ("snapshot checksum", report.snapshot_checksum, inputs.manifest["checksum"]),
        ("experiment checksum", report.experiment_sha256, inputs.approval["experiment_sha256"]),
        ("risk checksum", report.risk_sha256, inputs.approval["risk_sha256"]),
        ("exploration spread", report.spread_bps, inputs.spread_bps),
    )
    for field, saved, approved in bindings:
        if saved != approved:
            raise ValueError(f"saved report {field} disagrees with the approved split")
    if report.infrastructure_sensitivity_usd != infrastructure_sensitivity(
        inputs.start, inputs.end
    ):
        raise ValueError("saved fixed-window data cost disagrees with the approved dates")

    embedded = list((report.entry_observations or {}).values())
    attempts = []
    for scenario in report.scenarios:
        evidence = scenario.execution_evidence
        attempts.extend(evidence.attempts)
        embedded.extend(
            exit_.stop_observation for exit_ in evidence.exits if exit_.stop_observation is not None
        )

    needed = defaultdict(set)
    for observation in embedded:
        if observation.session_date is None or observation.bar is None:
            raise ValueError("saved source has no session date or minute bar")
        needed[observation.session_date].add(observation.bar.start)
    for attempt in attempts:
        session = attempt.intent.session_date
        if session is None:
            raise ValueError("saved attempt has no session date")
        opening, closing = _session_times(session)
        if not opening <= attempt.intent.available_at <= closing:
            raise ValueError("saved attempt was decided outside its approved session")
        starts = needed[session]
        if attempt.status == "session_ended_before_execution":
            if attempt.checked_at != closing or attempt.execution_start + MINUTE <= closing:
                raise ValueError("saved session-end attempt disagrees with the approved close")
        else:
            if attempt.checked_at > closing:
                raise ValueError("saved execution check is after the approved close")
            starts.add(attempt.execution_start)
    if not needed.keys() <= set(inputs.days):
        raise ValueError("saved evidence refers to a session outside the approved snapshot")

    check_decision_policy = report.entry_observations is not None
    lookup, bars_by_close = {}, {}
    days_to_open = inputs.days if check_decision_policy else sorted(needed)
    for day in days_to_open:
        starts = needed.get(day, ())
        if starts or check_decision_policy:
            bars = inputs.session_bars(day)
            lookup.update(
                (source.bar.start, source)
                for source in bars
                if source.bar is not None and source.bar.start in starts
            )
            if check_decision_policy:
                bars_by_close[day] = {
                    source.bar.end: source for source in bars if source.bar is not None
                }
    if lookup.keys() != set().union(*needed.values()):
        raise ValueError("saved source minute is missing from the approved snapshot")
    for observation in embedded:
        assert observation.bar is not None
        if observation != lookup[observation.bar.start]:
            raise ValueError(
                f"saved source at {observation.bar.start.isoformat()} "
                "disagrees with the approved minute"
            )

    for attempt in attempts:
        if attempt.status == "session_ended_before_execution":
            continue
        source = lookup[attempt.execution_start]
        visible = source if source.available_at <= attempt.checked_at else None
        if attempt.observation != visible:
            raise ValueError(
                f"saved execution source at {attempt.execution_start.isoformat()} "
                "disagrees with the approved minute"
            )
    receipt = {
        "approval_sha256": inputs.approval_sha256,
        "snapshot_checksum": inputs.manifest["checksum"],
        "availability_basis": HISTORICAL_BAR_AVAILABILITY,
        "sessions_with_source_checks": len(needed),
        "distinct_source_minutes_verified": len(lookup),
        "attempts_checked_against_snapshot": len(attempts),
        "fixed_window_data_cost_verified": True,
    }
    if check_decision_policy:
        hours = {day: _session_times(day) for day in inputs.days}
        first_exits = risk_halts = entry_cutoffs = events = 0
        decisions = {cutoff: [] for cutoff in entry_query}
        identities = []
        rules = {}
        explanation_sources = EntrySources()
        for scenario in report.scenarios:
            explanations = {cutoff: EntryExplanation(explanation_sources) for cutoff in entry_query}
            try:
                exits_verified, halts_verified, entries_checked, events_verified = (
                    verify_decision_policy(
                        scenario, hours, bars_by_close, explanations=explanations
                    )
                )
            except ValueError as error:
                raise ValueError(f"scenario {scenario.identity()}: {error}") from error
            first_exits += exits_verified
            risk_halts += halts_verified
            entry_cutoffs += entries_checked
            events += events_verified
            if entry_query:
                identities.append(
                    {
                        "arm": scenario.arm,
                        "hypothesis": scenario.hypothesis,
                        "profit_stop": scenario.profit_stop,
                        "slippage_bps_per_side": scenario.slippage_bps_per_side,
                    }
                )
            for cutoff, explanation in explanations.items():
                result = explanation.result
                if entry_timeline and "entry_rule" in result:
                    rule = result.pop("entry_rule")
                    digest = observation_digest(rule)
                    rules.setdefault(digest, rule)
                    result["entry_rule_id"] = digest
                decisions[cutoff].append(result)
        receipt["first_exit_cutoffs_verified"] = first_exits
        receipt["risk_halt_transitions_verified"] = risk_halts
        receipt["entry_cutoffs_checked_for_omissions"] = entry_cutoffs
        receipt["scenario_events_verified"] = events
        receipt["unresolved_position_flags_verified"] = sum(
            scenario.unresolved_position is not None for scenario in report.scenarios
        )
        if entry_timeline:
            receipt["entry_explanations"] = {
                "session_date_et": explanation_day.isoformat(),
                "observations": explanation_sources.observations,
                "entry_rules": rules,
                "scenarios": identities,
                "cutoffs": [
                    {"cutoff_at_utc": cutoff.isoformat(), "decisions": rows}
                    for cutoff, rows in decisions.items()
                ],
            }
        elif entry_query:
            (cutoff,) = entry_query
            receipt["entry_explanations"] = {
                "cutoff_at_utc": cutoff.isoformat(),
                "session_date_et": explanation_day.isoformat(),
                "observations": explanation_sources.observations,
                "scenarios": [
                    {**identity, **result}
                    for identity, result in zip(identities, decisions[cutoff], strict=True)
                ],
            }
    if wash_sale_as_of is not None:
        receipt["wash_sale_flags"] = replay_wash_sale_flags(
            report.scenarios, inputs.days, wash_sale_as_of
        )
    return receipt


def _entry_query(
    at: datetime | None, between: tuple[datetime, datetime] | None
) -> tuple[datetime, ...]:
    if between is None:
        return (utc(at),) if at is not None else ()
    if at is not None:
        raise ValueError("choose either one entry cutoff or an entry range")
    start, end = map(utc, between)
    if start > end or start.astimezone(EASTERN).date() != end.astimezone(EASTERN).date():
        raise ValueError("entry range must be ordered and fall within one New York session date")
    if (end - start) % MINUTE:
        raise ValueError("entry range requires completed regular-session minute cutoffs")
    return tuple(start + index * MINUTE for index in range((end - start) // MINUTE + 1))


def verify_execution_evidence(
    raw: bytes,
    *,
    split: str,
    verify_sources: bool = False,
    wash_sale_as_of: datetime | None = None,
    explain_entry_at: datetime | None = None,
    explain_entry_between: tuple[datetime, datetime] | None = None,
    fill_trace: FillTraceRequest | None = None,
) -> dict:
    """Verify saved execution evidence and optionally inspect approved replay cutoffs."""
    try:
        report = SavedReport.model_validate_json(raw)
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
        where = ".".join(map(str, issue["loc"])) or "report"
        raise ValueError(f"invalid execution evidence at {where}: {issue['msg']}") from None
    schema = report.execution_evidence.schema_id
    if report.split != split or schema not in (
        EXECUTION_EVIDENCE_SCHEMA,
        ENTRY_EVIDENCE_SCHEMA,
        SIZING_EVIDENCE_SCHEMA,
    ):
        raise ValueError("execution evidence split or schema does not match")
    verify_sizing = schema == SIZING_EVIDENCE_SCHEMA
    if wash_sale_as_of is not None:
        if not verify_sources or not verify_sizing or report.registration != "v0.1.0":
            raise ValueError("wash-sale flags require source-verified v0.1.0 sizing evidence")
        wash_sale_as_of = utc(wash_sale_as_of)
    if report.infrastructure_baseline_usd != 0:
        raise ValueError("saved replay baseline data cost must be zero")
    sources = report.entry_observations if schema != EXECUTION_EVIDENCE_SCHEMA else None
    if explain_entry_at is not None or explain_entry_between is not None:
        if not verify_sources or sources is None:
            raise ValueError("entry explanation requires source-verified entry evidence")
    entry_query = _entry_query(explain_entry_at, explain_entry_between)
    if fill_trace is not None and (not verify_sources or sources is None):
        raise ValueError("fill trace requires source-verified entry evidence")
    if schema != EXECUTION_EVIDENCE_SCHEMA:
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
            _verify_scenario(
                scenario,
                report.spread_bps,
                report.infrastructure_sensitivity_usd,
                sources,
                verify_sizing=verify_sizing,
            )
        except ValueError as error:
            raise ValueError(f"scenario {scenario.identity()}: {error}") from error
    receipt = {
        "scope": "saved_execution_evidence",
        "split": report.split,
        "report_sha256": sha256(raw).hexdigest(),
        "snapshot_manifest_sha256": report.execution_evidence.snapshot_manifest_sha256,
        "scenarios_verified": len(report.scenarios),
        "accounting_scenarios_verified": len(report.scenarios),
        "attempts_verified": sum(len(row.execution_evidence.attempts) for row in report.scenarios),
        "order_attempt_sequence_verified": True,
        "exits_verified": sum(len(row.execution_evidence.exits) for row in report.scenarios),
        "fills_verified": sum(len(row.execution_evidence.fills) for row in report.scenarios),
    }
    if sources is not None:
        entries = [
            entry for row in report.scenarios for entry in row.execution_evidence.entries or ()
        ]
        rejected = [
            entry for row in report.scenarios for entry in row.execution_evidence.rejections or ()
        ]
        if sources.keys() != {
            digest for entry in (*entries, *rejected) for digest in entry.observation_ids
        }:
            raise ValueError("entry source catalog contains unused observations")
        receipt["entries_verified"] = len(entries)
        if verify_sizing:
            receipt["entry_sizing_checks_verified"] = len(entries) + len(rejected)
            receipt["rejected_entries_verified"] = len(rejected)
    if verify_sources:
        receipt["source_verification"] = _check_approved_sources(
            report,
            wash_sale_as_of=wash_sale_as_of,
            entry_query=entry_query,
            entry_timeline=explain_entry_between is not None,
        )
        if fill_trace is not None:
            assert sources is not None
            receipt["source_verification"]["fill_trace"] = project_verified_fill(
                report, sources, fill_trace
            )
    return receipt
