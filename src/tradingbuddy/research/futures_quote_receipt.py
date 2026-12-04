"""Verify a locally recorded Databento MBP-1 observation at a research cutoff."""

import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from buddycore.contracts import utc
from tradingbuddy.research.xlf_basket_readiness import EASTERN

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
NANOSECONDS_PER_MICROSECOND = 1_000
UNDEF_PRICE = (1 << 63) - 1
F_LAST = 1 << 7
F_MAYBE_BAD_BOOK = 1 << 2
UNUSABLE_FLAGS = (1 << 5) | (1 << 3) | F_MAYBE_BAD_BOOK
XLF_FUTURE = re.compile(r"XAF[HMUZ][0-9]")

TimestampNs = Annotated[int, Field(ge=0, lt=1 << 64)]
InstrumentId = Annotated[int, Field(gt=0, lt=1 << 32)]
Size = Annotated[int, Field(ge=0, lt=1 << 32)]
Price = Annotated[int, Field(ge=-(1 << 63), le=UNDEF_PRICE)]
One = Annotated[int, Field(ge=1, le=1)]


def epoch_ns(timestamp: datetime) -> int:
    return ((utc(timestamp) - EPOCH) // timedelta(microseconds=1)) * NANOSECONDS_PER_MICROSECOND


class ReceiptFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LiveSymbolMapping(ReceiptFields):
    stype_in: Literal["raw_symbol"]
    stype_in_symbol: str
    stype_out: Literal["raw_symbol"]
    stype_out_symbol: str
    instrument_id: InstrumentId
    start_ts: TimestampNs
    end_ts: TimestampNs
    local_received_ns: TimestampNs


class TopOfBook(ReceiptFields):
    rtype: One
    publisher_id: One
    instrument_id: InstrumentId
    ts_event: TimestampNs
    ts_recv: TimestampNs
    local_received_ns: TimestampNs
    flags: Annotated[int, Field(ge=0, lt=1 << 8)]
    bid_px_00: Price
    ask_px_00: Price
    bid_sz_00: Size
    ask_sz_00: Size


class LiveQuoteReceipt(ReceiptFields):
    """The recorder's envelope for one subscription and its local clocks."""

    version: One
    dataset: Literal["GLBX.MDP3"]
    book_schema: Literal["mbp-1"] = Field(alias="schema")
    mode: Literal["live"]
    mapping: LiveSymbolMapping
    book: TopOfBook
    available_at_ns: TimestampNs


def verify_futures_quote(
    raw: bytes, *, contract: str, cutoff: datetime, max_quote_age: timedelta
) -> dict:
    """Assess a recorder receipt without substituting vendor time for local availability."""
    if max_quote_age <= timedelta(0) or not XLF_FUTURE.fullmatch(contract):
        raise ValueError("Expected an exact contract and a positive quote age")
    cutoff = utc(cutoff)
    cutoff_ns = epoch_ns(cutoff)
    max_age_ns = (max_quote_age // timedelta(microseconds=1)) * NANOSECONDS_PER_MICROSECOND
    result = {
        "contract": contract,
        "cutoff_utc": cutoff.isoformat(),
        "session_date_et": cutoff.astimezone(EASTERN).date().isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
    }
    receipt = LiveQuoteReceipt.model_validate_json(raw)
    book, mapping = receipt.book, receipt.mapping
    if receipt.available_at_ns > cutoff_ns:
        return {**result, "status": "available_after_cutoff"}
    if not (
        mapping.stype_in_symbol == mapping.stype_out_symbol == contract
        and mapping.instrument_id == book.instrument_id
        and mapping.start_ts <= book.ts_event < mapping.end_ts
    ):
        return {**result, "status": "exact_contract_unverified"}
    if not (
        0 < book.ts_event <= book.ts_recv <= book.local_received_ns <= receipt.available_at_ns
        and 0 < mapping.local_received_ns <= receipt.available_at_ns
    ):
        return {**result, "status": "invalid_receipt_clocks"}
    if book.flags & UNUSABLE_FLAGS or not book.flags & F_LAST:
        return {**result, "status": "unusable_book_flags"}
    if not (
        book.bid_sz_00 > 0
        and book.ask_sz_00 > 0
        and 0 < book.bid_px_00 <= book.ask_px_00 < UNDEF_PRICE
    ):
        return {**result, "status": "unusable_book"}
    age_ns = cutoff_ns - book.ts_event
    if age_ns > max_age_ns:
        return {**result, "status": "stale_quote", "quote_age_at_cutoff_ns": age_ns}
    return {
        **result,
        "status": "two_sided_by_cutoff",
        "instrument_id": book.instrument_id,
        "event_ns": book.ts_event,
        "vendor_received_ns": book.ts_recv,
        "mapping_received_ns": mapping.local_received_ns,
        "local_received_ns": book.local_received_ns,
        "available_at_ns": receipt.available_at_ns,
        "quote_age_at_cutoff_ns": age_ns,
    }
