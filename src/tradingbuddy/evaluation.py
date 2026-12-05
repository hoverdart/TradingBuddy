"""Offline scenario matrix and gated access to approved replay snapshots."""

import json
from calendar import monthrange
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from typing import Literal

import pandas as pd

from buddycore.contracts import Fill, MarketObservation, OrderIntent
from buddycore.execution.sim import SubsequentMinuteSimulator
from tradingbuddy.config import parse_config, unresolved_fields
from tradingbuddy.data.access import _check
from tradingbuddy.data.approved_replay import HISTORICAL_BAR_AVAILABILITY, load_approved_bars
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.replay import _session_bars
from tradingbuddy.data.validate import validate_bars
from tradingbuddy.strategies.mandate import Arm, cash_equity
from tradingbuddy.strategies.replay import Hypothesis
from tradingbuddy.strategies.replay_sizing import STARTING_CASH
from tradingbuddy.strategies.synthetic_runner import ReplayResult, _run_mandate

Split = Literal["exploration", "validation"]
Session = tuple[date, Iterable[MarketObservation]]
SCENARIOS = (0, 2, 5, 10)
PRIMARY = 5
EXECUTION_EVIDENCE_SCHEMA = "minute_replay_execution_evidence_v1"
ENTRY_EVIDENCE_SCHEMA = "minute_replay_execution_evidence_v2"
SIZING_EVIDENCE_SCHEMA = "minute_replay_execution_evidence_v3"
Arms = tuple[tuple[Hypothesis, Arm, bool], ...]
ARMS: Arms = (
    ("H1", "cash", False),
    ("H1", "buy_and_hold", False),
    ("H1", "strategy", False),
    ("H1", "strategy", True),
    ("H1", "random", False),
    ("H2", "strategy", False),
    ("H2", "strategy", True),
    ("H2", "random", False),
)

TREND_ARMS: Arms = (("H3", "cash", False), ("H3", "strategy", False), ("H3", "random", False))


@dataclass(frozen=True)
class ApprovedReplayInputs:
    frame: pd.DataFrame
    manifest: dict
    approval: dict
    approval_sha256: str
    start: date
    end: date
    days: tuple[date, ...]

    def session_bars(self, day: date) -> list[MarketObservation]:
        return _session_bars(self.frame, symbol="XLF", feed="sip", session_date=str(day))

    def sessions(self) -> Iterator[tuple[date, list[MarketObservation]]]:
        for day in self.days:
            yield day, self.session_bars(day)

    @property
    def spread_bps(self) -> Decimal:
        try:
            spread = Decimal(str(self.approval["exploration_spread_bps"]))
        except InvalidOperation as error:
            raise ValueError("Approved spread must be a finite, non-negative decimal") from error
        if not spread.is_finite() or spread < 0:
            raise ValueError("Approved spread must be a finite, non-negative decimal")
        return spread


def infrastructure_sensitivity(start: date, end: date) -> Decimal:
    if end < start:
        raise ValueError("reversed infrastructure period")
    total = Decimal(0)
    first = start
    while first <= end:
        month_days = monthrange(first.year, first.month)[1]
        last = min(end, first.replace(day=month_days))
        total += Decimal(99) * ((last - first).days + 1) / month_days
        first = last + timedelta(days=1)
    return total.quantize(Decimal("0.01"))


def replay_fill_row(intent: OrderIntent, fill: Fill) -> dict:
    return {
        "decision_at": intent.available_at.isoformat(),
        "fill_at": fill.available_at.isoformat(),
        "order_id": intent.client_order_id,
        "side": intent.side,
        "shares": int(fill.quantity),
        "price": str(fill.price),
        "fees": str(fill.fees),
    }


def _summarize(results: tuple[ReplayResult, ...], infrastructure: Decimal) -> dict:
    ending = results[-1].account
    postings = [posting for result in results for posting in result.postings]
    buys = [posting.fill for posting in postings if posting.intent.side == "buy"]
    sells = [posting.fill for posting in postings if posting.intent.side == "sell"]
    exposure = sum(
        (
            (sell.available_at - buy.available_at).total_seconds()
            for buy, sell in zip(buys, sells, strict=False)
        ),
        0,
    )
    change = None if ending.position is not None else cash_equity(ending) - STARTING_CASH
    return {
        "sessions_processed": len(results),
        "halted": results[-1].halted,
        "unresolved_position": ending.position is not None,
        "buy_fills": len(buys),
        "sell_fills": len(sells),
        "closed_position_seconds": int(exposure),
        "regulatory_fees": str(sum((posting.fill.fees for posting in postings), Decimal(0))),
        "net_change_usd": None if change is None else str(change),
        "net_change_after_fixed_window_data_cost_usd": None
        if change is None
        else str(change - infrastructure),
        "events": [
            {"at": event.at.isoformat(), "reason": event.reason}
            for result in results
            for event in result.events
        ],
        "fills": [replay_fill_row(posting.intent, posting.fill) for posting in postings],
    }


def observation_digest(payload: dict) -> str:
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def entry_inputs_digest(observation_ids: Iterable[str]) -> str:
    return sha256("\n".join(observation_ids).encode()).hexdigest()


class EntrySources:
    """Deduplicate the approved one-symbol, one-feed minute archive across scenarios."""

    def __init__(self) -> None:
        self.observations: dict[str, dict] = {}
        self._identifiers: dict[datetime, str] = {}

    def identifier(self, observation: MarketObservation) -> str:
        assert observation.bar is not None
        timestamp = observation.bar.start
        if timestamp not in self._identifiers:
            payload = observation.model_dump(mode="json")
            digest = observation_digest(payload)
            self.observations[digest] = payload
            self._identifiers[timestamp] = digest
        return self._identifiers[timestamp]

    def evidence(self, stop_price: Decimal, observations: Iterable[MarketObservation]) -> dict:
        identifiers = [self.identifier(observation) for observation in observations]
        return {
            "stop_price": str(stop_price),
            "observation_ids": identifiers,
            "inputs_sha256": entry_inputs_digest(identifiers),
        }


def _execution_evidence(results: tuple[ReplayResult, ...], sources: EntrySources) -> dict:
    attempts = []
    exits = []
    entries = []
    rejections = []
    for result in results:
        for entry in result.entry_evidence:
            entries.append(
                {
                    "order_id": entry.order_id,
                    **sources.evidence(entry.stop_price, entry.observations),
                }
            )
        for rejected in result.rejected_entries:
            rejections.append(
                {
                    "at": rejected.at.isoformat(),
                    "session_date": result.account.session_date.isoformat(),
                    "reason": rejected.reason,
                    **sources.evidence(rejected.stop_price, rejected.observations),
                }
            )
        for attempt in result.execution_attempts:
            observation = attempt.observation
            attempts.append(
                {
                    "intent": attempt.intent.model_dump(mode="json"),
                    "execution_start": attempt.execution_start.isoformat(),
                    "checked_at": attempt.checked_at.isoformat(),
                    "status": attempt.status,
                    "observation": observation.model_dump(mode="json") if observation else None,
                    "fill_id": attempt.fill_id,
                }
            )
        for event in result.events:
            evidence = event.exit_evidence
            if evidence is None:
                continue
            observation = evidence.stop_observation
            exits.append(
                {
                    "at": event.at.isoformat(),
                    "reason": event.reason,
                    "entry_fill_id": evidence.entry_fill_id,
                    "exit_order_id": evidence.exit_order_id,
                    "stop_price": str(evidence.stop_price)
                    if evidence.stop_price is not None
                    else None,
                    "stop_observation": observation.model_dump(mode="json")
                    if observation
                    else None,
                }
            )
    return {
        "entries": entries,
        "rejections": rejections,
        "attempts": attempts,
        "exits": exits,
        "fills": [
            posting.fill.model_dump(mode="json")
            for result in results
            for posting in result.postings
        ],
    }


def _scenario_matrix(
    sessions: Iterable[Session],
    *,
    spread_bps: Decimal,
    feed: str,
    infrastructure_start: date,
    infrastructure_end: date,
    arms: Arms = ARMS,
    include_execution_evidence: bool = False,
) -> dict:
    materialized = tuple((day, tuple(observations)) for day, observations in sessions)
    if not materialized:
        raise ValueError("at least one evaluation session is required")
    infrastructure = infrastructure_sensitivity(infrastructure_start, infrastructure_end)
    rows = []
    sources = EntrySources() if include_execution_evidence else None
    for slippage in SCENARIOS:
        simulator = SubsequentMinuteSimulator(spread_bps=spread_bps, slippage_bps=Decimal(slippage))
        for hypothesis, arm, profit_stop in arms:
            results = _run_mandate(
                materialized,
                hypothesis=hypothesis,
                simulator=simulator,
                arm=arm,
                profit_stop=profit_stop,
                feed=feed,
                retain_entry_evidence=sources is not None,
            )
            row = {
                "hypothesis": hypothesis if arm in ("strategy", "random") else None,
                "arm": arm,
                "profit_stop": profit_stop,
                "slippage_bps_per_side": slippage,
                "primary": slippage == PRIMARY,
                **_summarize(results, infrastructure),
            }
            if sources is not None:
                row["execution_evidence"] = _execution_evidence(results, sources)
            rows.append(row)
    matrix = {
        "spread_bps": str(spread_bps),
        "infrastructure_baseline_usd": "0.00",
        "infrastructure_sensitivity_usd": str(infrastructure),
        "scenarios": rows,
    }
    if sources is not None:
        matrix["entry_observations"] = sources.observations
    return matrix


def evaluate_synthetic(sessions: Iterable[Session], *, spread_bps: Decimal) -> dict:
    materialized = tuple(sessions)
    if not materialized:
        raise ValueError("at least one evaluation session is required")
    return _scenario_matrix(
        materialized,
        spread_bps=spread_bps,
        feed="synthetic",
        infrastructure_start=materialized[0][0],
        infrastructure_end=materialized[-1][0],
    )


def load_approved_replay_inputs(
    split: Split,
    *,
    config_dir: Path = Path("configs"),
    data_dir: Path = Path("data"),
) -> ApprovedReplayInputs:
    """Read the frozen approved data without evaluating a strategy."""
    if split not in ("exploration", "validation"):
        raise ValueError("only exploration and validation may be evaluated")
    experiment_path, risk_path, approval_path = (
        _check(config_dir / name)
        for name in ("experiment_v0.yaml", "risk_v0.yaml", "replay_approval_v1.yaml")
    )
    experiment_raw, risk_raw = (path.read_bytes() for path in (experiment_path, risk_path))
    experiment, risk = map(parse_config, (experiment_raw, risk_raw))
    if (
        experiment.get("phase") != "offline_evaluation"
        or experiment.get("universe") != ["XLF"]
        or experiment.get("research_feed") != "sip"
        or any(
            cfg.get("mode") != "replay"
            or cfg.get("live_enabled") is not False
            or cfg.get("frozen") is not True
            or unresolved_fields(cfg)
            for cfg in (experiment, risk)
        )
    ):
        raise RuntimeError("historical evaluation requires the frozen offline protocol")
    approval_raw = approval_path.read_bytes()
    approval = parse_config(approval_raw)
    if split not in approval.get("approved_splits", ()):
        raise RuntimeError(f"{split} evaluation is outside the approved scope")
    if (
        approval.get("experiment_sha256") != sha256(experiment_raw).hexdigest()
        or approval.get("risk_sha256") != sha256(risk_raw).hexdigest()
        or approval.get("implementation") != "minute-mandate-v1"
    ):
        raise RuntimeError("historical approval does not match the frozen configuration")
    bounds = experiment["date_splits"][split]
    start, end = (date.fromisoformat(str(bounds[name])) for name in ("start", "end"))
    approved_root = _check(data_dir / "approved" / split)
    snapshot = _check(approved_root / "XLF-sip-raw")
    if snapshot.parent != approved_root:
        raise ValueError("snapshot must reside directly in the requested approved split")
    frame, manifest = load_approved_bars(
        snapshot, symbol="XLF", feed="sip", manifest_sha256=approval["snapshot_manifests"][split]
    )
    if manifest.get("split") != split or manifest.get("date_bounds") != {
        "start": str(start),
        "end": str(end),
    }:
        raise ValueError("snapshot does not match the frozen split dates")
    days = tuple(session.date() for session in schedule(str(start), str(end)).index)
    if set(frame.session_date) != {day.isoformat() for day in days}:
        raise ValueError("snapshot sessions do not match the frozen exchange calendar")
    if type(manifest.get("record_count")) is not int or manifest["record_count"] != len(frame):
        raise ValueError("Approved replay manifest count disagrees with the snapshot")
    if not validate_bars(frame, str(start), str(end))["decision_data_ready"]:
        raise ValueError("Approved replay split has missing or invalid decision data")
    return ApprovedReplayInputs(
        frame, manifest, approval, sha256(approval_raw).hexdigest(), start, end, days
    )


def verify_approved_inputs(split: Split) -> dict:
    """Check the approved inputs through evaluator session assembly, without scoring."""
    inputs = load_approved_replay_inputs(split)
    spread = inputs.spread_bps
    session_minutes = Counter(len(observations) for _, observations in inputs.sessions())
    bar_count = sum(minutes * count for minutes, count in session_minutes.items())
    if bar_count != inputs.manifest["record_count"]:
        raise ValueError("Replay session bars disagree with the approved manifest count")
    return {
        "split": split,
        "date_bounds": {"start": str(inputs.start), "end": str(inputs.end)},
        "symbol": "XLF",
        "feed": "sip",
        "adjustment": "raw",
        "implementation": inputs.approval["implementation"],
        "availability_basis": HISTORICAL_BAR_AVAILABILITY,
        "snapshot_manifest_sha256": inputs.approval["snapshot_manifests"][split],
        "snapshot_checksum": inputs.manifest["checksum"],
        "experiment_sha256": inputs.approval["experiment_sha256"],
        "risk_sha256": inputs.approval["risk_sha256"],
        "exploration_spread_bps": str(spread),
        "sessions": session_minutes.total(),
        "sessions_by_minute_count": dict(sorted(session_minutes.items())),
        "bars": bar_count,
    }


def evaluate_approved(
    split: Split,
    *,
    config_dir: Path = Path("configs"),
    data_dir: Path = Path("data"),
    trend_challenger: bool = False,
    include_execution_evidence: bool = False,
) -> dict:
    inputs = load_approved_replay_inputs(split, config_dir=config_dir, data_dir=data_dir)
    report = {
        "split": split,
        "registration": "v1-slower-trend-challenger" if trend_challenger else "v0.1.0",
        "snapshot_checksum": inputs.manifest["checksum"],
        "experiment_sha256": inputs.approval["experiment_sha256"],
        "risk_sha256": inputs.approval["risk_sha256"],
        **_scenario_matrix(
            inputs.sessions(),
            spread_bps=inputs.spread_bps,
            feed="sip",
            infrastructure_start=inputs.start,
            infrastructure_end=inputs.end,
            arms=TREND_ARMS if trend_challenger else ARMS,
            include_execution_evidence=include_execution_evidence,
        ),
    }
    if include_execution_evidence:
        report["execution_evidence"] = {
            "schema": SIZING_EVIDENCE_SCHEMA,
            "implementation": inputs.approval["implementation"],
            "snapshot_manifest_sha256": inputs.approval["snapshot_manifests"][split],
        }
    return report
