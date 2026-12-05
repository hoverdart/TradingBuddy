"""Project an observed VIX1D input at the XLF opening cutoff."""

from collections.abc import Iterable
from datetime import date, timedelta
from hashlib import sha256
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from buddycore.contracts import PositiveDecimal
from tradingbuddy.data.calendar import schedule

EASTERN = ZoneInfo("America/New_York")
FIRST_LIVE_SESSION = date(2023, 4, 24)
FEED = "cboe_cgif_main"
SYMBOL = "VIX1D"
TimestampNs = Annotated[int, Field(gt=0, lt=1 << 63)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Vix1dReceipt(BaseModel):
    """One normalized recorder receipt with the original feed message reference."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    feed: Literal["cboe_cgif_main"]
    symbol: Literal["VIX1D"]
    session_date: date
    delivery: Literal["live", "delayed", "archive", "reconstructed"]
    message_kind: Literal["index_value", "daily_summary", "settlement"]
    quality: Literal["normal", "indicative", "unknown"]
    disseminated_at_ns: TimestampNs
    received_at_ns: TimestampNs
    available_at_ns: TimestampNs
    value: PositiveDecimal
    feed_message_sha256: Sha256

    @model_validator(mode="after")
    def clock_order(self) -> "Vix1dReceipt":
        if not self.disseminated_at_ns <= self.received_at_ns <= self.available_at_ns:
            raise ValueError(
                "VIX1D dissemination, receipt and availability clocks are out of order"
            )
        local = pd.Timestamp(self.disseminated_at_ns, unit="ns", tz="UTC").tz_convert(EASTERN)
        if local.date() != self.session_date:
            raise ValueError("VIX1D dissemination disagrees with the Eastern session date")
        return self


def earliest_receipt(receipt):
    return (
        receipt.available_at_ns,
        receipt.received_at_ns,
        receipt.feed_message_sha256,
        str(receipt.value),
    )


def opening_vix1d_input(
    session: date,
    receipts: Iterable[Vix1dReceipt],
    *,
    max_event_age: timedelta | None,
) -> dict:
    """Select the latest observable live tick, with no default freshness limit."""
    if max_event_age is not None and max_event_age <= timedelta(0):
        raise ValueError("VIX1D freshness limit must be positive")
    day = session.isoformat()
    calendar = schedule(day, day)
    if len(calendar) != 1:
        raise ValueError("VIX1D cutoff requires an exchange session")
    opened = calendar.open.iloc[0]
    cutoff = opened + pd.Timedelta(minutes=30)
    evidence = {
        "feed": FEED,
        "symbol": SYMBOL,
        "session_date_et": day,
        "cutoff_utc": cutoff.isoformat(),
    }
    if session < FIRST_LIVE_SESSION:
        return {**evidence, "status": "before_public_launch"}

    visible = [
        receipt
        for receipt in receipts
        if receipt.session_date == session
        and receipt.delivery == "live"
        and receipt.message_kind == "index_value"
        and opened.value <= receipt.disseminated_at_ns
        and receipt.available_at_ns <= cutoff.value
    ]
    if not visible:
        return {**evidence, "status": "no_visible_live_index_value"}

    latest = max(receipt.disseminated_at_ns for receipt in visible)
    records = [receipt for receipt in visible if receipt.disseminated_at_ns == latest]
    age_ns = cutoff.value - latest
    evidence.update(
        disseminated_at_utc=pd.Timestamp(latest, unit="ns", tz="UTC").isoformat(),
        event_age_ns=age_ns,
        feed_message_sha256s=sorted({receipt.feed_message_sha256 for receipt in records}),
    )
    if len({receipt.value for receipt in records}) != 1:
        return {**evidence, "status": "conflicting_latest_index_value"}
    if any(receipt.quality != "normal" for receipt in records):
        return {**evidence, "status": "latest_index_status_unverified"}
    if max_event_age is None:
        return {**evidence, "status": "freshness_limit_unresolved"}
    limit_ns = pd.Timedelta(max_event_age).value
    evidence["max_event_age_ns"] = limit_ns
    if age_ns > limit_ns:
        return {**evidence, "status": "stale_index_value"}

    first = min(records, key=earliest_receipt)
    return {
        **evidence,
        "status": "observed",
        "value": str(first.value),
        "received_at_utc": pd.Timestamp(first.received_at_ns, unit="ns", tz="UTC").isoformat(),
        "available_at_utc": pd.Timestamp(first.available_at_ns, unit="ns", tz="UTC").isoformat(),
        "normalized_receipt_sha256": sha256(first.model_dump_json().encode()).hexdigest(),
    }
