"""Measure observation-window needs for the unregistered C20 timing draft."""

import argparse
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

import observe_eia_crude_inventory as publisher
import observe_eia_release_quotes as market
import pandas as pd
from pydantic import Field

from buddycore.contracts import UTCDateTime
from tradingbuddy.data.access import _check
from tradingbuddy.research.proposal import ProposalRecord

PROPOSAL = Path("research/proposals/c20-eia-continuation-clock-v1.json")
PositiveMinutes = Annotated[int, Field(gt=0)]
NonnegativeMinutes = Annotated[int, Field(ge=0)]


class Timing(ProposalRecord):
    publisher_window_minutes: PositiveMinutes
    reference_minutes: PositiveMinutes
    confirmation_minutes: PositiveMinutes
    decision_lag_minutes: NonnegativeMinutes
    postdecision_observation_minutes: NonnegativeMinutes


class ClockDraft(ProposalRecord):
    schema_version: Literal[1]
    kind: Literal["eia_continuation_timing_feasibility"]
    proposal_id: Literal["c20-eia-continuation-clock-v1"]
    lead_id: Literal["C20"]
    status: Literal["draft"]
    authored_at: UTCDateTime
    hypothesis: str
    reference: str
    comparator: str
    unresolved: tuple[str, ...]
    timing: Timing


def setup_window(mark, receipt, timing):
    limit = mark + timedelta(minutes=timing.publisher_window_minutes)
    if not mark <= receipt <= limit:
        return None
    anchor = receipt.ceil("min")
    confirmation = anchor + timedelta(minutes=timing.reference_minutes)
    confirmation_end = confirmation + timedelta(minutes=timing.confirmation_minutes)
    decision = confirmation_end + timedelta(minutes=timing.decision_lag_minutes)
    return {
        "publisher_available_at_utc": receipt.isoformat(),
        "reference_start_utc": anchor.isoformat(),
        "confirmation_start_utc": confirmation.isoformat(),
        "confirmation_end_utc": confirmation_end.isoformat(),
        "decision_cutoff_utc": decision.isoformat(),
        "observe_through_utc": (
            decision + timedelta(minutes=timing.postdecision_observation_minutes)
        ).isoformat(),
    }


def slot_coverage(slot, timing):
    mark, base_end = pd.Timestamp(slot["mark_utc"]), pd.Timestamp(slot["end_utc"])
    capture_end = market.planned_capture_end(slot)
    limit = mark + timedelta(minutes=timing.publisher_window_minutes)
    instants = {"scheduled_mark": mark}
    for index, offset in enumerate(publisher.SLOTS_MINUTES, start=1):
        instants[f"just_after_poll_{index}"] = mark + timedelta(minutes=offset, microseconds=1)
    instants["latest_admissible_receipt"] = limit
    scenarios = {}
    for label, received in instants.items():
        window = setup_window(mark, received, timing)
        if window is None:
            scenarios[label] = {
                "status": "outside_draft_publisher_window",
                "publisher_available_at_utc": received.isoformat(),
            }
            continue
        required = pd.Timestamp(window["observe_through_utc"])
        scenarios[label] = {
            **window,
            "decision_in_primary_window": pd.Timestamp(window["decision_cutoff_utc"]) <= base_end,
            "observation_in_supplemental_capture": required <= capture_end,
        }
    last = pd.Timestamp(scenarios["latest_admissible_receipt"]["observe_through_utc"])
    return {
        "session_date_et": slot["session_date_et"],
        "scheduled_release_utc": mark.isoformat(),
        "primary_window_end_utc": base_end.isoformat(),
        "planned_capture_end_utc": capture_end.isoformat(),
        "worst_case_observe_through_utc": last.isoformat(),
        "additional_observation_minutes_after_primary_window": (last - base_end)
        / timedelta(minutes=1),
        "scenarios": scenarios,
    }


def report(draft, digest):
    return {
        "scope": "eia_continuation_clock_feasibility",
        "status": draft.status,
        "proposal_sha256": digest,
        "timing": draft.timing.model_dump(),
        "unresolved": draft.unresolved,
        "release_sessions": [
            slot_coverage(slot, draft.timing)
            for _, slot in sorted(market.plan().items())
            if slot["role"] == "release"
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--proposal", type=Path, default=Path(__file__).resolve().parents[1] / PROPOSAL
    )
    args = parser.parse_args()
    try:
        raw = _check(args.proposal).read_bytes()
        draft = ClockDraft.model_validate_json(raw)
        if args.proposal.stem != draft.proposal_id:
            raise ValueError("Proposal ID and filename disagree")
        result = report(draft, sha256(raw).hexdigest())
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
