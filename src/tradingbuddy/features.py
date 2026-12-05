"""Point-in-time minute-bar inputs and complete five-minute candles."""

from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal

from buddycore.bars import has_completed_bar_receipt
from buddycore.contracts import Bar, MarketObservation, utc

MINUTE = timedelta(minutes=1)
FIVE_MINUTES = 5 * MINUTE


class TracedMinutes(dict[datetime, Bar]):
    """Collect the keyed minute lookups used by the entry rules."""

    def __init__(
        self, minutes: dict[datetime, Bar] | None = None, *, track_missing: bool = False
    ) -> None:
        super().__init__(minutes or {})
        self.accessed: set[datetime] = set()
        self.missing: set[datetime] = set()
        self.track_missing = track_missing

    def __getitem__(self, start: datetime) -> Bar:
        try:
            bar = super().__getitem__(start)
        except KeyError:
            if self.track_missing:
                self.missing.add(start)
            raise
        self.accessed.add(start)
        return bar

    def get(self, start: datetime, default=None):
        try:
            return self[start]
        except KeyError:
            return default

    def __contains__(self, start: object) -> bool:
        found = super().__contains__(start)
        if isinstance(start, datetime):
            if found:
                self.accessed.add(start)
            elif self.track_missing:
                self.missing.add(start)
        return found


def visible_minutes(
    observations: Iterable[MarketObservation], *, as_of: datetime, session_open: datetime
) -> dict[datetime, Bar]:
    cutoff = utc(as_of)
    opening = utc(session_open)
    minutes = {}
    identity = None
    for observation in observations:
        if observation.available_at > cutoff:
            continue
        bar = observation.bar
        if bar is None or bar.start < opening or bar.end > cutoff:
            continue
        if observation.available_at < bar.end:
            raise ValueError("minute bar marked available before completion")
        if observation.availability_basis == "observed_receipt" and not has_completed_bar_receipt(
            observation
        ):
            raise ValueError(
                "observed minute bar receipt must fall between completion and availability"
            )
        series = (
            observation.symbol,
            observation.feed,
            observation.adjustment,
            observation.session_date,
        )
        if identity is None:
            identity = series
        if identity != series:
            raise ValueError("one symbol, feed, adjustment and session required")
        if bar.end - bar.start != MINUTE or (bar.start - opening) % MINUTE:
            raise ValueError("unaligned minute bar")
        if bar.start in minutes:
            raise ValueError("duplicate minute bar")
        minutes[bar.start] = bar
    return minutes


def complete_minutes(minutes: dict[datetime, Bar], start: datetime, count: int) -> list[Bar] | None:
    bars = []
    for index in range(count):
        bar = minutes.get(start + index * MINUTE)
        if bar is None:
            return None
        bars.append(bar)
    return bars


def five_minute_candle(minutes: dict[datetime, Bar], start: datetime) -> Bar | None:
    bars = complete_minutes(minutes, start, 5)
    if bars is None:
        return None
    return Bar(
        start=start,
        end=bars[-1].end,
        open=bars[0].open,
        high=max(bar.high for bar in bars),
        low=min(bar.low for bar in bars),
        close=bars[-1].close,
        volume=sum(bar.volume for bar in bars),
    )


def session_vwap(bars: list[Bar]) -> Decimal | None:
    volume = sum(bar.volume for bar in bars)
    if not volume:
        return None
    weighted = sum((bar.high + bar.low + bar.close) * bar.volume for bar in bars)
    return weighted / (3 * volume)
