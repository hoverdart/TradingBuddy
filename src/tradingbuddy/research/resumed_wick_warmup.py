"""Rehearse wick-rule input warmup after a confirmed exchange resumption."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from buddycore.contracts import MarketObservation, utc
from tradingbuddy.features import FIVE_MINUTES
from tradingbuddy.research.alpaca_status_projection import (
    StatusReceipt,
    TradingStatus,
    visible_resume_after_halt,
)
from tradingbuddy.research.candle_receipts import (
    EASTERN,
    CandleReceipt,
    assemble_five_minute_receipt,
)

REQUIRED_CANDLES = 7  # Six comparison candles and the candidate candle in H2.


@dataclass(frozen=True)
class ResumedWickWarmup:
    resumption: TradingStatus
    start: datetime
    end: datetime
    candles: tuple[CandleReceipt, ...]

    @property
    def available_at(self) -> datetime | None:
        observations = tuple(candle.observation for candle in self.candles)
        if len(observations) != REQUIRED_CANDLES or any(item is None for item in observations):
            return None
        return max(item.available_at for item in observations if item is not None)


def wick_warmup_after_resume(
    observations: Iterable[MarketObservation],
    statuses: Iterable[StatusReceipt],
    *,
    feed: str,
    symbol: str,
    session_open: datetime,
    session_close: datetime,
    subscribed_at: pd.Timestamp,
    as_of: datetime,
) -> ResumedWickWarmup | None:
    """Inspect the first seven whole candles after the halt and resume became visible."""
    opening, closing, cutoff = map(utc, (session_open, session_close, as_of))
    session = opening.astimezone(EASTERN).date()
    if (
        not opening < closing
        or closing.astimezone(EASTERN).date() != session
        or opening.second
        or opening.microsecond
    ):
        raise ValueError("Expected a minute-aligned New York session")
    resume = visible_resume_after_halt(
        statuses,
        feed=feed,
        symbol=symbol,
        session=session,
        subscribed_at=subscribed_at,
        as_of=pd.Timestamp(cutoff),
    )
    if resume is None or not pd.Timestamp(opening) <= resume.event_at < pd.Timestamp(closing):
        return None

    offset = (resume.available_at - pd.Timestamp(opening)).ceil(FIVE_MINUTES)
    start = (pd.Timestamp(opening) + offset).to_pydatetime()
    end = start + REQUIRED_CANDLES * FIVE_MINUTES
    if end > closing:
        return ResumedWickWarmup(resume, start, end, ())

    visible = [
        item
        for item in observations
        if item.available_at <= cutoff and item.bar is not None and start <= item.bar.start < end
    ]
    identities = {(item.instrument_id, item.symbol, item.feed) for item in visible}
    if len(identities) > 1 or any(
        ticker != symbol or source != feed for _, ticker, source in identities
    ):
        raise ValueError("Expected one observed series on the resumption feed")
    candles = tuple(
        assemble_five_minute_receipt(
            visible, session_open=opening, start=start + index * FIVE_MINUTES, as_of=cutoff
        )
        for index in range(REQUIRED_CANDLES)
    )
    return ResumedWickWarmup(resume, start, end, candles)
