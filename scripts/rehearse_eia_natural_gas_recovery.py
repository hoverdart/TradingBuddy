"""Rehearse the draft C21 timing on generated publisher and IEX quote receipts."""

import json
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Literal

import observe_eia_natural_gas_quotes as capture
import observe_eia_release_quotes as market
import pandas as pd
from opening_quote_clock import boundary_state

from buddycore.contracts import UTCDateTime
from tradingbuddy.research.proposal import ProposalRecord

PROPOSAL = Path("research/proposals/c21-eia-recovery-clock-v1.json")
TICK = timedelta(microseconds=1)
MINUTE = timedelta(minutes=1)
SYMBOL = "FCG"
Stage = Literal["reference", "dip", "recovery"]


class Timing(ProposalRecord):
    publisher_window_minutes: Literal[8]
    dip_after_receipt_minutes: Literal[1]
    recovery_after_receipt_minutes: Literal[2]


class Draft(ProposalRecord):
    schema_version: Literal[1]
    kind: Literal["eia_natural_gas_recovery_timing_feasibility"]
    proposal_id: Literal["c21-eia-recovery-clock-v1"]
    lead_id: Literal["C21"]
    status: Literal["draft"]
    authored_at: UTCDateTime
    hypothesis: str
    reference: str
    setup: str
    comparator: str
    timing: Timing
    unresolved: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    name: str
    implied_flow: int = -3
    net_change: int = 5
    publisher_offset: timedelta = timedelta(minutes=1, seconds=4)
    dip_cents: int = 2990
    recovery_cents: int = 3010
    missing: Stage | None = None
    late_receipt: Stage | None = None
    at_event_cutoff: Stage | None = None
    conflicting_dip: timedelta | None = None
    crossed_recovery: bool = False


CASES = (
    Case("withdrawal_with_recovery"),
    Case("injection_with_recovery", implied_flow=3),
    Case("flat_flow_with_recovery", implied_flow=0),
    Case("dip_equals_reference", dip_cents=3000),
    Case("recovery_equals_reference", recovery_cents=3000),
    Case("missing_reference", missing="reference"),
    Case("dip_received_after_cutoff", late_receipt="dip"),
    Case("recovery_received_after_cutoff", late_receipt="recovery"),
    Case("recovery_event_at_cutoff", at_event_cutoff="recovery"),
    Case("dip_conflict_at_cutoff", conflicting_dip=timedelta()),
    Case("dip_conflict_after_cutoff", conflicting_dip=TICK),
    Case("recovery_book_crossed", crossed_recovery=True),
    Case("second_publisher_poll", publisher_offset=timedelta(minutes=6, seconds=4)),
    Case("publisher_at_window_end", publisher_offset=8 * MINUTE),
    Case("publisher_after_window", publisher_offset=8 * MINUTE + TICK),
)


def quote_frame(event, received, cents, *, crossed=False):
    row = {
        "T": "q",
        "S": SYMBOL,
        "t": event.isoformat(),
        "bx": "V",
        "ax": "V",
        "bp": (cents + 1 if crossed else cents - 1) / 100,
        "ap": (cents - 1 if crossed else cents + 1) / 100,
        "bs": 100,
        "as": 100,
    }
    return received, json.dumps([row])


def frames_for(case, cutoffs):
    prices = {"reference": 3000, "dip": case.dip_cents, "recovery": case.recovery_cents}
    frames = []
    for stage, cutoff in cutoffs.items():
        if stage == case.missing:
            continue
        event = cutoff if stage == case.at_event_cutoff else cutoff - TICK
        received = cutoff + TICK if stage == case.late_receipt else cutoff
        if stage == "dip" and case.conflicting_dip is not None:
            frames.append(quote_frame(event - TICK, cutoff - TICK, prices[stage]))
        frames.append(
            quote_frame(
                event,
                received,
                prices[stage],
                crossed=stage == "recovery" and case.crossed_recovery,
            )
        )
        if stage == "dip" and case.conflicting_dip is not None:
            frames.append(quote_frame(event, cutoff + case.conflicting_dip, 3005))
    return frames


def midpoint_snapshot(quotes, cutoff):
    book, count = market.latest_quote(quotes, cutoff)
    state = {**boundary_state(book, cutoff), "visible_updates": count}
    if state["status"] == "two_sided_quote":
        ((_, bid, _, _, ask, _),) = book.books
        state["midpoint"] = str((Decimal(bid) + Decimal(ask)) / 2)
    return state


def rehearse_case(case, slot, timing):
    mark = pd.Timestamp(slot["mark_utc"])
    start, end = pd.Timestamp(slot["start_utc"]), pd.Timestamp(slot["end_utc"])
    anchor = mark + case.publisher_offset
    result = {
        "publisher_available_at_utc": anchor.isoformat(),
        "ungated": "withheld",
        "flow_gated": "withheld",
    }
    if not mark <= anchor <= mark + timing.publisher_window_minutes * MINUTE:
        return {**result, "status": "publisher_outside_window"}
    cutoffs = {
        "reference": mark,
        "dip": anchor + timing.dip_after_receipt_minutes * MINUTE,
        "recovery": anchor + timing.recovery_after_receipt_minutes * MINUTE,
    }
    if cutoffs["reference"] - MINUTE < start or cutoffs["recovery"] > end:
        raise ValueError("The draft checkpoint lies outside the planned quote capture")
    frames = frames_for(case, cutoffs)
    quotes, _ = market.market_from_frames(
        frames, capture.gas.RELEASE, start, end, include_bars=False, symbols=(SYMBOL,)
    )
    snapshots = {
        stage: {"cutoff_utc": cutoff.isoformat(), **midpoint_snapshot(quotes[SYMBOL], cutoff)}
        for stage, cutoff in cutoffs.items()
    }
    serialized = json.dumps([(received.isoformat(), raw) for received, raw in frames]).encode()
    result.update(
        published_implied_flow_bcf=case.implied_flow,
        published_net_change_bcf=case.net_change,
        synthetic_frames_sha256=sha256(serialized).hexdigest(),
        snapshots=snapshots,
    )
    if any(row["status"] != "two_sided_quote" for row in snapshots.values()):
        return {**result, "status": "missing_unambiguous_midpoint"}
    reference, dip, recovered = (Decimal(row["midpoint"]) for row in snapshots.values())
    setup = dip < reference < recovered
    ungated = "setup_present" if setup else "setup_absent"
    gated = "filtered_by_implied_flow" if setup and case.implied_flow >= 0 else ungated
    return {**result, "status": "checked", "ungated": ungated, "flow_gated": gated}


def rehearse(raw):
    draft = Draft.model_validate_json(raw)
    slot = capture.plan()["release"]
    return {
        "scope": "eia_natural_gas_recovery_synthetic_rehearsal",
        "proposal_status": draft.status,
        "proposal_sha256": sha256(raw).hexdigest(),
        "unresolved": draft.unresolved,
        "cases": {case.name: rehearse_case(case, slot, draft.timing) for case in CASES},
    }


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / PROPOSAL
    print(json.dumps(rehearse(path.read_bytes()), indent=2, allow_nan=False))
