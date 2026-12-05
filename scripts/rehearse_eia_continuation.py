"""Reconstruct the draft C20 setup from generated receipts in an isolated archive."""

import base64
import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import observe_eia_crude_inventory as publisher
import observe_eia_release_quotes as market
import pandas as pd
from audit_eia_matched_receipts import publisher_evidence
from plan_eia_continuation_clock import PROPOSAL, ClockDraft, setup_window
from probe_alpaca_stream import URL

from tradingbuddy.research.registration import publish

SESSION = date(2026, 12, 9)
MINUTE = timedelta(minutes=1)
TICK = timedelta(microseconds=1)


@dataclass(frozen=True)
class Case:
    name: str
    publisher_offset: timedelta = timedelta(minutes=1, seconds=4)
    change: int = -1000
    close: int = 103
    missing_reference: bool = False
    late_confirmation: bool = False
    revision_offset: timedelta | None = None
    late_quote: bool = False


CASES = (
    Case("draw_and_breakout"),
    Case("build_and_breakout", change=1000),
    Case("equality_at_range_high", close=102),
    Case("missing_reference_minute", missing_reference=True),
    Case("confirmation_after_cutoff", late_confirmation=True),
    Case("revision_at_cutoff", close=102, revision_offset=timedelta()),
    Case("revision_after_cutoff", close=102, revision_offset=TICK),
    Case("quote_after_cutoff", late_quote=True),
    Case("second_poll_breakout", publisher_offset=timedelta(minutes=6, seconds=4)),
    Case("publisher_after_window", publisher_offset=timedelta(minutes=8) + TICK),
)


def write_publisher(root, receipt, change):
    week = SESSION - timedelta(days=5)
    prior = week - timedelta(days=7)
    started = receipt - timedelta(seconds=4)
    level = 420_000 + change
    inventory = {
        publisher.TITLE: [
            {
                "label": "United States",
                "data_points": {
                    week.strftime("%m/%d/%y"): str(level),
                    prior.strftime("%m/%d/%y"): "420000",
                    "week-on-week change": str(change),
                },
            }
        ]
    }
    csv = (
        "Release_Date,Date,Region,Sourcekey,Value,Suppression_Flag\n"
        f"{SESSION},{prior},U.S.,WCESTUS1,420000,\n"
        f"{SESSION},{week},U.S.,WCESTUS1,{level},\n"
    )
    payloads = {"inventory": json.dumps(inventory).encode(), "edition": csv.encode()}
    sources = {}
    for index, (role, filename) in enumerate(publisher.FILES.items()):
        requested = started + timedelta(seconds=2 * index)
        body = payloads[role]
        sources[role] = {
            "url": publisher.endpoint(filename),
            "redirect_endpoint": None,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": (requested + timedelta(seconds=1)).isoformat(),
            "http_status": 200,
            "error": None,
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        }
    path = root / publisher.ARCHIVE / "scheduled" / str(SESSION) / "synthetic.json"
    publish(
        path,
        {
            "scope": publisher.SCOPE,
            "release_date_et": str(SESSION),
            "mode": "scheduled",
            "started_at_utc": started.isoformat(),
            "responses": sources,
        },
    )
    publish(
        path.with_suffix(".publication.json"),
        {
            "available_at_utc": receipt.isoformat(),
            "report_sha256": sha256(path.read_bytes()).hexdigest(),
        },
    )


def bar(at, *, close=101, channel="b"):
    return {
        "T": channel,
        "S": "XLE",
        "t": at.isoformat(),
        "o": 100,
        "h": max(102, close),
        "l": 99,
        "c": close,
        "v": 100,
    }


def write_market(root, slot, window, timing, case):
    start = pd.Timestamp(slot["start_utc"])
    end = market.planned_capture_end(slot)
    subscribed = start - timedelta(seconds=5)
    deadline = end + market.BAR_GRACE
    frames = [
        (subscribed, {"T": "success", "msg": "connected"}),
        (subscribed, {"T": "success", "msg": "authenticated"}),
        (
            subscribed,
            {
                "T": "subscription",
                "quotes": market.SYMBOLS,
                "bars": market.SYMBOLS,
                "updatedBars": market.SYMBOLS,
            },
        ),
    ]
    if window is not None:
        reference = pd.Timestamp(window["reference_start_utc"])
        confirmation = pd.Timestamp(window["confirmation_start_utc"])
        cutoff = pd.Timestamp(window["decision_cutoff_utc"])
        for index in range(timing.reference_minutes):
            if case.missing_reference and index == 0:
                continue
            opened = reference + index * MINUTE
            frames.append((opened + MINUTE + TICK, bar(opened)))
        receipt = cutoff + TICK if case.late_confirmation else confirmation + MINUTE + TICK
        frames.append((receipt, bar(confirmation, close=case.close)))
        if case.revision_offset is not None:
            frames.append(
                (cutoff + case.revision_offset, bar(confirmation, close=103, channel="u"))
            )
        quote = {
            "T": "q",
            "S": "XLE",
            "t": (cutoff - timedelta(seconds=1)).isoformat(),
            "bx": "V",
            "ax": "V",
            "bp": 103,
            "ap": 103.01,
            "bs": 100,
            "as": 100,
        }
        frames.append((cutoff + TICK if case.late_quote else cutoff, quote))
    frames.sort(key=lambda frame: frame[0])
    raw = "".join(
        json.dumps({"received_at": at.isoformat(), "raw": json.dumps([row])}) + "\n"
        for at, row in frames
    ).encode()
    folder = root / market.ARCHIVE / str(SESSION)
    folder.mkdir(parents=True)
    (folder / "frames.jsonl").write_bytes(raw)
    publish(
        folder / "manifest.json",
        {
            "endpoint": URL,
            "feed": "iex",
            "session_date_et": str(SESSION),
            "mode": "capture",
            "requested_quotes": market.SYMBOLS,
            "requested_bars": market.SYMBOLS,
            "requested_updated_bars": market.SYMBOLS,
            "started_at": subscribed.isoformat(),
            "finished_at": deadline.isoformat(),
            "window_start_at": start.isoformat(),
            "window_end_at": end.isoformat(),
            "capture_deadline_at": deadline.isoformat(),
            "websockets_version": "synthetic",
            "interruption": None,
            "frame_count": len(frames),
            "frames_sha256": sha256(raw).hexdigest(),
        },
    )


def reconstruct(root, slot, timing):
    mark = pd.Timestamp(slot["mark_utc"])
    exposure_end = market.planned_capture_end(slot)
    as_of = exposure_end + market.BAR_GRACE
    source_end = mark + timedelta(minutes=timing.publisher_window_minutes)
    source = publisher_evidence(root, SESSION, {**slot, "end_utc": source_end.isoformat()}, as_of)
    result = {"publisher_status": source["status"], "ungated": "withheld", "draw_gated": "withheld"}
    if source["status"] != "observed_in_window":
        return result
    receipt = source["receipt"]
    window = setup_window(mark, pd.Timestamp(receipt["available_at_utc"]), timing)
    start = pd.Timestamp(window["reference_start_utc"])
    confirmation = pd.Timestamp(window["confirmation_start_utc"])
    confirmation_end = pd.Timestamp(window["confirmation_end_utc"])
    cutoff = pd.Timestamp(window["decision_cutoff_utc"])
    result.update(
        window=window,
        publisher_archive_sha256=receipt["archive_sha256"],
        published_change_thousand_barrels=receipt["facts"]["published_change_thousand_barrels"],
    )
    observed, evidence = market.verify(
        root / market.ARCHIVE / str(SESSION), slot, captured_by=as_of
    )
    if (
        evidence is None
        or evidence[1] is None
        or cutoff > pd.Timestamp(observed.get("supplemental_observation_end_utc", slot["end_utc"]))
    ):
        return {**result, "missing_inputs": ["market_capture"]}
    snapshot = market.market_checkpoint(
        evidence, pd.Timestamp(slot["start_utc"]), exposure_end, cutoff
    )
    bars = {
        pd.Timestamp(row["minute_start_utc"]): row
        for row in snapshot["completed_bars"]["XLE"]["minutes"]
    }
    used = {t: bars[t] for t in pd.date_range(start, confirmation_end - MINUTE, freq="min")}
    missing = [t.isoformat() for t, bar_row in used.items() if bar_row["status"] != "available"]
    quote = snapshot["quotes"]["XLE"]
    if quote["status"] != "two_sided_quote":
        missing.append("decision_quote")
    result.update(
        market_frames_sha256=observed["raw_frames_sha256"],
        xle_bars=[
            {key: value for key, value in row.items() if key != "bar"} for row in used.values()
        ],
        xle_quote_status=quote["status"],
        missing_inputs=missing,
    )
    if missing:
        return result
    high = max(Decimal(row["bar"]["high"]) for t, row in used.items() if t < confirmation)
    confirmation_row = used[confirmation]
    close = Decimal(confirmation_row["bar"]["close"])
    continuation = close > high
    change = result["published_change_thousand_barrels"]
    result.update(
        reference_high=str(high),
        confirmation_close=str(close),
        ungated="setup_present" if continuation else "setup_absent",
        draw_gated="setup_present"
        if continuation and change < 0
        else ("filtered_by_inventory" if continuation else "setup_absent"),
    )
    return result


def rehearse(raw):
    draft = ClockDraft.model_validate_json(raw)
    if draft.timing.confirmation_minutes != 1:
        raise ValueError("The rehearsal implements one confirmation minute")
    slot = market.plan()[SESSION]
    mark = pd.Timestamp(slot["mark_utc"])
    results = {}
    with TemporaryDirectory(prefix="eia-c20-rehearsal-") as temporary:
        for case in CASES:
            root = Path(temporary).resolve() / case.name
            receipt = mark + case.publisher_offset
            window = setup_window(mark, receipt, draft.timing)
            write_publisher(root, receipt, case.change)
            write_market(root, slot, window, draft.timing, case)
            results[case.name] = reconstruct(root, slot, draft.timing)
    return {
        "scope": "eia_continuation_synthetic_rehearsal",
        "proposal_status": draft.status,
        "proposal_sha256": sha256(raw).hexdigest(),
        "unresolved": draft.unresolved,
        "cases": results,
    }


if __name__ == "__main__":
    proposal = Path(__file__).resolve().parents[1] / PROPOSAL
    print(json.dumps(rehearse(proposal.read_bytes()), indent=2, allow_nan=False))
