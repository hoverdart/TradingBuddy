"""Project a trade's verified entry and exit evidence at a replay cutoff."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Annotated

from pydantic import BaseModel, Field

from buddycore.contracts import Fill, MarketObservation, UTCDateTime

if TYPE_CHECKING:
    from tradingbuddy.research.replay_evidence import SavedAttempt, SavedReport


class FillTraceRequest(BaseModel):
    fill_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    as_of: UTCDateTime


def _execution(attempt: SavedAttempt, fills: dict[str, Fill], cutoff: datetime) -> dict:
    result = fill = None
    if attempt.checked_at <= cutoff:
        result = attempt.model_dump(mode="json", exclude={"intent", "execution_start"})
        if attempt.fill_id is not None:
            fill = fills[attempt.fill_id].model_dump(mode="json")
    return {
        "intent": attempt.intent.model_dump(mode="json"),
        "execution_start": attempt.execution_start.isoformat(),
        "result": result,
        "fill": fill,
    }


def project_verified_fill(
    report: SavedReport, sources: dict[str, MarketObservation], query: FillTraceRequest
) -> dict:
    """Join one visible fill to its trade in each independently verified scenario."""
    traces, observations = [], {}
    for scenario in report.scenarios:
        evidence = scenario.execution_evidence
        selected = next(
            (
                fill
                for fill in evidence.fills
                if fill.fill_id == query.fill_id and fill.available_at <= query.as_of
            ),
            None,
        )
        if selected is None:
            continue
        fills = {fill.fill_id: fill for fill in evidence.fills}
        attempts = {attempt.intent.client_order_id: attempt for attempt in evidence.attempts}
        exit_event = next(
            (
                event
                for event in evidence.exits
                if event.at <= query.as_of
                and (
                    event.entry_fill_id == selected.fill_id
                    or event.exit_order_id == selected.broker_order_id
                )
            ),
            None,
        )
        entry_fill = fills[exit_event.entry_fill_id] if exit_event is not None else selected
        assert evidence.entries is not None
        entry = next(
            item for item in evidence.entries if item.order_id == entry_fill.broker_order_id
        )
        for digest in entry.observation_ids:
            if digest not in observations:
                observations[digest] = sources[digest].model_dump(mode="json")
        traces.append(
            {
                "scenario": list(scenario.identity()),
                "entry": {
                    "inputs": entry.model_dump(mode="json"),
                    "execution": _execution(attempts[entry.order_id], fills, query.as_of),
                },
                "exit": {
                    "decision": exit_event.model_dump(mode="json"),
                    "execution": _execution(attempts[exit_event.exit_order_id], fills, query.as_of),
                }
                if exit_event is not None
                else None,
            }
        )
    return {
        "fill_id": query.fill_id,
        "cutoff_at_utc": query.as_of.isoformat(),
        "status": "verified_fill" if traces else "fill_unavailable",
        "registration": report.registration,
        "implementation": report.execution_evidence.implementation,
        "experiment_sha256": report.experiment_sha256,
        "risk_sha256": report.risk_sha256,
        "entry_observations": observations,
        "scenarios": traces,
    }
