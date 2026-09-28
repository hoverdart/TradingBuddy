"""Calendar-aware availability filtering, independent of intraday strategy policy."""

from datetime import datetime, timedelta
from typing import Protocol

import exchange_calendars as xcals
import pandas as pd

from buddycore.contracts import MarketObservation, utc


class Calendar(Protocol):
    def is_open_on_minute(self, minute: pd.Timestamp) -> bool: ...
    def minute_to_session(self, minute: pd.Timestamp) -> pd.Timestamp: ...
    def session_close(self, session: pd.Timestamp) -> pd.Timestamp: ...


class ReplayClock:
    def __init__(
        self,
        bars: list[MarketObservation],
        calendar: Calendar | None = None,
        bar_interval: timedelta = timedelta(minutes=1),
    ) -> None:
        if bar_interval <= timedelta(0):
            raise ValueError("positive bar interval required")
        self.calendar = (
            calendar if calendar is not None else xcals.get_calendar("XNYS", side="left")
        )
        self.bar_interval = bar_interval
        self._bars = tuple(sorted(bars, key=lambda item: (item.available_at, item.event_time)))
        for observation in self._bars:
            bar = observation.bar
            if bar is None or bar.end - bar.start != bar_interval:
                raise ValueError("clock requires bars matching configured interval")
            start = pd.Timestamp(bar.start)
            if not self.calendar.is_open_on_minute(start):
                raise ValueError("bar starts outside calendar session")
            session = self.calendar.minute_to_session(start)
            if pd.Timestamp(bar.end) > self.calendar.session_close(session):
                raise ValueError("bar crosses session close")
            if observation.session_date is None or observation.session_date != session.date():
                raise ValueError("missing or incorrect exchange session date")

    def visible_bars(self, as_of: datetime) -> tuple[MarketObservation, ...]:
        cutoff = utc(as_of)
        return tuple(
            item
            for item in self._bars
            if item.available_at <= cutoff and item.bar is not None and item.bar.end <= cutoff
        )
