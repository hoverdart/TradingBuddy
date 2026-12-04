"""Assemble point-in-time candles from observed minute-bar receipts."""

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from zoneinfo import ZoneInfo

from buddycore.contracts import MarketObservation, utc
from tradingbuddy.features import FIVE_MINUTES, MINUTE, five_minute_candle, visible_minutes

EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class CandleReceipt:
    observation: MarketObservation | None
    missing_minute_starts: tuple[datetime, ...] = ()
    duplicate_minute_starts: tuple[datetime, ...] = ()


def assemble_five_minute_receipt(
    observations: Iterable[MarketObservation],
    *,
    session_open: datetime,
    start: datetime,
    as_of: datetime,
) -> CandleReceipt:
    """Use only same-series, completed minute bars that were visible by the cutoff."""
    opening, first, cutoff = map(utc, (session_open, start, as_of))
    day = opening.astimezone(EASTERN).date()
    end = first + FIVE_MINUTES
    if (
        first < opening
        or opening.second
        or opening.microsecond
        or (first - opening) % FIVE_MINUTES
        or end.astimezone(EASTERN).date() != day
    ):
        raise ValueError("Expected a five-minute candle aligned to its New York session")

    expected = tuple(first + index * MINUTE for index in range(5))
    visible = [
        item
        for item in observations
        if item.available_at <= cutoff and item.bar is not None and first <= item.bar.start < end
    ]
    if (
        any(
            item.session_date != day
            or item.adjustment != "raw"
            or item.availability_basis != "observed_receipt"
            or item.received_time is None
            or item.event_time != item.bar.start
            or item.exchange_timestamp != item.bar.start
            or item.bar.start not in expected
            or item.bar.end - item.bar.start != MINUTE
            for item in visible
        )
        or len({(item.instrument_id, item.symbol, item.feed) for item in visible}) > 1
    ):
        raise ValueError("Expected one aligned raw series with observed minute receipts")

    counts = Counter(item.bar.start for item in visible)
    usable = [item for item in visible if item.bar.volume > 0]
    usable_starts = {item.bar.start for item in usable}
    missing = tuple(stamp for stamp in expected if stamp not in usable_starts)
    duplicate = tuple(stamp for stamp in expected if counts[stamp] > 1)
    if missing or duplicate:
        return CandleReceipt(None, missing, duplicate)

    ordered = sorted(usable, key=lambda item: item.bar.start)
    inputs = [item.model_dump(mode="json") for item in ordered]
    digest = sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    bar = five_minute_candle(visible_minutes(ordered, as_of=cutoff, session_open=opening), first)
    original = ordered[0]
    receipt = MarketObservation(
        event_time=first,
        available_at=max(item.available_at for item in ordered),
        session_date=original.session_date,
        instrument_id=original.instrument_id,
        symbol=original.symbol,
        feed=original.feed,
        exchange_timestamp=first,
        received_time=max(item.received_time for item in ordered),
        retrieval_time=max(item.retrieval_time for item in ordered),
        availability_basis="observed_receipt",
        vendor_response_hash=digest,
        adjustment=original.adjustment,
        bar=bar,
    )
    return CandleReceipt(receipt)
