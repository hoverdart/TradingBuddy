"""Check recorded synthetic fill quotes against timestamped quote receipts."""

import json
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from hashlib import sha256

from buddycore.contracts import Fill, MarketObservation, OrderIntent, Quote
from tradingbuddy.research.limit_rehearsal import OrderUpdate
from tradingbuddy.research.spy_allocation_rehearsal import SYMBOL

TAPE_SCHEMA = "synthetic_quote_receipts_v1"


def _receipt_priority(row: MarketObservation):
    return row.available_at, row.vendor_response_hash, row.received_time


def _index_visible_tape(
    tape: Iterable[MarketObservation], session: date, cutoff: datetime
) -> tuple[dict[Quote, MarketObservation], dict]:
    quotes = {}
    instruments = set()
    encoded_receipts = []
    for row in tape:
        if row.available_at > cutoff:
            continue
        quote = row.quote
        if (
            quote is None
            or row.symbol != SYMBOL
            or row.feed != "synthetic"
            or row.adjustment != "raw"
            or row.session_date != session
            or row.availability_basis != "observed_receipt"
            or row.received_time is None
            or not row.event_time <= row.received_time <= row.retrieval_time
            or quote.timestamp != row.event_time
            or quote.timestamp != row.exchange_timestamp
            or not row.vendor_response_hash
        ):
            raise ValueError(
                "Expected raw, observed synthetic quote receipts for the journal session"
            )
        instruments.add(row.instrument_id)
        encoded_receipts.append(
            json.dumps(row.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        )
        prior = quotes.get(quote)
        if prior is None or _receipt_priority(row) < _receipt_priority(prior):
            quotes[quote] = row
    if len(instruments) > 1:
        raise ValueError("Expected one instrument in the synthetic quote tape")
    digest = sha256(f"{TAPE_SCHEMA}\n".encode())
    for encoded in sorted(encoded_receipts):
        digest.update(f"{encoded}\n".encode())
    return quotes, {
        "schema": TAPE_SCHEMA,
        "receipt_count": len(encoded_receipts),
        "sha256": digest.hexdigest(),
    }


def check_quote(quote, stage_at, visible):
    evidence = {"stage_at_utc": stage_at.isoformat()}
    if quote is None:
        return {**evidence, "status": "quote_not_recorded"}
    match = visible.get(quote)
    if match is None:
        return {**evidence, "status": "matching_receipt_not_observed"}
    return {
        **evidence,
        "status": "observed_by_stage" if match.available_at <= stage_at else "observed_after_stage",
        "event_at_utc": match.event_time.isoformat(),
        "received_at_utc": match.received_time.isoformat(),
        "available_at_utc": match.available_at.isoformat(),
        "vendor_response_hash": match.vendor_response_hash,
    }


def check_fill_quotes(
    tape: Iterable[MarketObservation],
    intents: Sequence[OrderIntent],
    receipts: Sequence[Fill | OrderUpdate],
    *,
    session: date,
    cutoff: datetime,
) -> dict:
    visible, tape_evidence = _index_visible_tape(tape, session, cutoff)
    decisions = {intent.client_order_id: intent.available_at for intent in intents}
    activations = {
        (
            item.broker_order.order_id if item.broker_order is not None else item.client_order_id
        ): item
        for item in receipts
        if isinstance(item, OrderUpdate) and item.action == "activate"
    }
    fills = [
        {
            "fill_id": fill.fill_id,
            "order_id": fill.broker_order_id,
            "decision_quote": check_quote(
                fill.quote_at_decision,
                decisions[activations[fill.broker_order_id].client_order_id],
                visible,
            ),
            "submission_quote": check_quote(
                fill.quote_at_submission, activations[fill.broker_order_id].event_time, visible
            ),
            "fill_quote": check_quote(fill.quote_at_fill, fill.event_time, visible),
        }
        for fill in receipts
        if isinstance(fill, Fill)
    ]
    return {"quote_tape_evidence": tape_evidence, "fill_quote_evidence": fills}
