"""Regular-session calendar and deterministic collection windows."""

from datetime import datetime
from functools import lru_cache

import exchange_calendars as xcals
import pandas as pd


@lru_cache(maxsize=1024)
def schedule(start: str, end: str) -> pd.DataFrame:
    if pd.Timestamp(end) < pd.Timestamp(start):
        raise ValueError("reversed calendar bounds")
    calendar = xcals.get_calendar(
        "XNYS",
        start=pd.Timestamp(start) - pd.Timedelta(days=14),
        end=pd.Timestamp(end) + pd.Timedelta(days=14),
        side="left",
    )
    return calendar.schedule.loc[start:end, ["open", "close"]].copy()


def expected_minutes(start: str, end: str) -> pd.DatetimeIndex:
    sessions = schedule(start, end)
    parts = [
        pd.date_range(row.open, row.close, freq="min", inclusive="left")
        for row in sessions.itertuples()
    ]
    result = pd.DatetimeIndex([], tz="UTC")
    for part in parts:
        result = result.append(part)
    return result


def collection_window(now: datetime, months: int = 24) -> tuple[str, str]:
    timestamp = pd.Timestamp(now)
    if timestamp.tz is None:
        raise ValueError("timezone-aware now required")
    today = timestamp.tz_convert("America/New_York").date()
    recent = schedule(str(today - pd.Timedelta(days=14)), str(today))
    completed = recent[recent["close"] <= timestamp]
    if completed.empty:
        raise ValueError("no completed session")
    end = completed.index[-1].date()
    start = (pd.Timestamp(end) - pd.DateOffset(months=months)).date()
    sessions = schedule(str(start), str(end))
    return str(sessions.index[0].date()), str(end)


def sampled_sessions(start: str, end: str, every: int = 5) -> list[str]:
    if every < 1:
        raise ValueError("positive sampling interval required")
    return [str(value.date()) for value in schedule(start, end).index[::every]]
