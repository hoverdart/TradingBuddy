"""Load approved historical bars through the current replay boundary."""

from pathlib import Path

import pandas as pd

from buddycore.clock import ReplayClock
from tradingbuddy.data.access import _check
from tradingbuddy.data.replay import _load_approved_bars, _session_bars

HISTORICAL_BAR_AVAILABILITY = "historical_bar_end_assumption"


def load_approved_bars(snapshot: Path, *, symbol: str, feed: str) -> tuple[pd.DataFrame, dict]:
    root = _check(snapshot)
    manifest = root / "manifest.json"
    if _check(manifest) != manifest:
        raise ValueError("Approved replay manifest must be a file at the snapshot root")
    frame, metadata = _load_approved_bars(root, symbol=symbol, feed=feed)
    check_historical_bar_clock(frame)
    return frame, metadata


def load_replay_session(
    snapshot: Path, *, symbol: str, feed: str, session_date: str
) -> ReplayClock:
    """Construct a clock for a complete approved session of raw historical bars."""
    frame, _ = load_approved_bars(snapshot, symbol=symbol, feed=feed)
    return ReplayClock(_session_bars(frame, symbol=symbol, feed=feed, session_date=session_date))


def check_historical_bar_clock(frame: pd.DataFrame) -> None:
    """Require the normalized historical timestamp and receipt fields used in replay."""
    timestamps = ("event_time", "bar_start", "bar_end", "available_at")
    required = {
        *timestamps,
        "availability_basis",
        "received_time",
        "regular_session",
        "session_date",
    }
    if missing := required.difference(frame.columns):
        raise ValueError(f"Approved replay missing clock fields: {', '.join(sorted(missing))}")
    for name in timestamps:
        values = frame[name]
        if (
            not isinstance(values.dtype, pd.DatetimeTZDtype)
            or str(values.dtype.tz) != "UTC"
            or values.hasnans
        ):
            raise ValueError(f"Approved replay {name} must contain timezone-aware UTC timestamps")
    if (
        not frame.event_time.eq(frame.bar_start).all()
        or not frame.bar_end.eq(frame.bar_start + pd.Timedelta(minutes=1)).all()
    ):
        raise ValueError("Approved replay bars must have aligned one-minute event and end times")
    if (
        not frame.available_at.eq(frame.bar_end).all()
        or not frame.availability_basis.eq(HISTORICAL_BAR_AVAILABILITY).fillna(False).all()
        or frame.received_time.notna().any()
    ):
        raise ValueError(
            "Approved replay must preserve the historical bar-end availability assumption"
        )
    if not frame.regular_session.eq(True).fillna(False).all():
        raise ValueError("Approved replay snapshot has rows outside the regular session")
    local_dates = frame.bar_start.dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d")
    if not frame.session_date.eq(local_dates).fillna(False).all():
        raise ValueError("Approved replay timestamp and New York session date disagree")
