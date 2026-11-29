"""Load one approved, complete session of historical bars for replay."""

from datetime import date
from pathlib import Path

import pandas as pd

from buddycore.clock import ReplayClock
from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.data.access import _check, load_analysis
from tradingbuddy.data.snapshots import verify_snapshot
from tradingbuddy.data.validate import validate_bars


def load_replay_session(
    snapshot: Path, *, symbol: str, feed: str, session_date: str
) -> ReplayClock:
    """Reject restricted, mixed, incomplete, or invalid data before clock construction.

    ``snapshot`` must be an approved exploration or validation snapshot. Historical
    ``available_at`` remains the recorded bar-end assumption, not measured latency.
    """
    frame, _ = _load_approved_bars(snapshot, symbol=symbol, feed=feed)
    return ReplayClock(_session_bars(frame, symbol=symbol, feed=feed, session_date=session_date))


def _load_approved_bars(snapshot: Path, *, symbol: str, feed: str) -> tuple[pd.DataFrame, dict]:
    root = _check(snapshot)
    if not ({"exploration", "validation"} & set(root.parts)) or "approved" not in root.parts:
        raise ValueError("Replay requires an approved exploration or validation snapshot")
    manifest = verify_snapshot(root)
    if manifest["symbol"] != symbol or manifest["feed"] != feed:
        raise ValueError("Snapshot symbol or feed mismatch")
    if manifest["adjustment"] != "raw":
        raise ValueError("Replay requires raw bars")
    frame = load_analysis(root / "normalized")
    if frame.empty:
        raise ValueError("Snapshot contains no bars")
    if (
        set(frame.symbol) != {symbol}
        or set(frame.feed) != {feed}
        or set(frame.adjustment) != {"raw"}
    ):
        raise ValueError("Mixed or incorrect replay series")
    return frame, manifest


def _session_bars(
    frame: pd.DataFrame, *, symbol: str, feed: str, session_date: str
) -> list[MarketObservation]:
    day = frame[frame.session_date == session_date]
    day = day[day.regular_session]
    report = validate_bars(day, session_date, session_date)
    if not report["decision_data_ready"]:
        raise ValueError("Session has missing or invalid decision data")
    bars = []
    for row in day.itertuples():
        bars.append(
            MarketObservation(
                event_time=row.event_time,
                available_at=row.available_at,
                session_date=date.fromisoformat(row.session_date),
                instrument_id=symbol,
                symbol=symbol,
                feed=feed,
                exchange_timestamp=row.event_time,
                received_time=None,
                retrieval_time=row.retrieval_time,
                availability_basis=row.availability_basis,
                vendor_response_hash=row.vendor_response_hash,
                adjustment="raw",
                bar=Bar(
                    start=row.bar_start,
                    end=row.bar_end,
                    open=row.open,
                    high=row.high,
                    low=row.low,
                    close=row.close,
                    volume=row.volume,
                ),
            )
        )
    return bars
