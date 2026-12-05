"""Calendar-aware availability filtering, independent of intraday strategy policy."""

from bisect import bisect_right
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Literal, Protocol, runtime_checkable

import exchange_calendars as xcals
import pandas as pd

from buddycore.bars import has_completed_bar_receipt
from buddycore.contracts import MarketObservation, utc


class Calendar(Protocol):
    def is_open_on_minute(self, minute: pd.Timestamp) -> bool: ...
    def minute_to_session(self, minute: pd.Timestamp) -> pd.Timestamp: ...
    def session_close(self, session: pd.Timestamp) -> pd.Timestamp: ...


@runtime_checkable
class SessionCalendar(Calendar, Protocol):
    def session_open(self, session: pd.Timestamp) -> pd.Timestamp: ...


class ReplayClock:
    """Expose completed bars at their receipt clock or historical availability clock.

    Use ``bar_interval="session"`` for bars spanning each scheduled open and close.
    A fixed interval continues to validate each bar's duration independently.
    """

    def __init__(
        self,
        bars: list[MarketObservation],
        calendar: Calendar | None = None,
        bar_interval: timedelta | Literal["session"] = timedelta(minutes=1),
    ) -> None:
        if bar_interval != "session" and (
            not isinstance(bar_interval, timedelta) or bar_interval <= timedelta(0)
        ):
            raise ValueError("positive bar interval or 'session' required")
        self.calendar = (
            calendar if calendar is not None else xcals.get_calendar("XNYS", side="left")
        )
        if bar_interval == "session" and not isinstance(self.calendar, SessionCalendar):
            raise ValueError("session bars require a calendar with scheduled opens and closes")
        self.bar_interval = bar_interval
        self._bars = tuple(sorted(bars, key=lambda item: (item.available_at, item.event_time)))
        release_times = []
        series_by_symbol: dict[str, tuple[str, str]] = {}
        for observation in self._bars:
            series = (observation.feed, observation.adjustment)
            if series_by_symbol.setdefault(observation.symbol, series) != series:
                raise ValueError(
                    f"Replay clock cannot mix feeds or adjustments for {observation.symbol}"
                )
            bar = observation.bar
            if bar is None or (bar_interval != "session" and bar.end - bar.start != bar_interval):
                raise ValueError("clock requires bars matching configured interval")
            start = pd.Timestamp(bar.start)
            if not self.calendar.is_open_on_minute(start):
                raise ValueError("bar starts outside calendar session")
            session = self.calendar.minute_to_session(start)
            end = pd.Timestamp(bar.end)
            close = self.calendar.session_close(session)
            if bar_interval == "session" and (
                start != self.calendar.session_open(session) or end != close
            ):
                raise ValueError("session bars must span the scheduled session open and close")
            if end > close:
                raise ValueError("bar crosses session close")
            if observation.session_date is None or observation.session_date != session.date():
                raise ValueError("missing or incorrect exchange session date")
            if (
                observation.availability_basis == "observed_receipt"
                and not has_completed_bar_receipt(observation)
            ):
                raise ValueError(
                    "observed bar receipt must fall between completion and availability"
                )
            release_times.append(max(observation.available_at, bar.end))
        self._release_times = tuple(release_times)
        self._ordered_releases = all(first <= second for first, second in pairwise(release_times))

    def visible_bars(self, as_of: datetime) -> tuple[MarketObservation, ...]:
        cutoff = utc(as_of)
        if self._ordered_releases:
            return self._bars[: bisect_right(self._release_times, cutoff)]
        return tuple(
            item
            for item, release in zip(self._bars, self._release_times, strict=True)
            if release <= cutoff
        )
