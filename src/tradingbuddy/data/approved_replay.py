"""Load approved historical bars through the current replay boundary."""

import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pandas as pd

from buddycore.clock import ReplayClock
from tradingbuddy.data.access import _check, checked_files
from tradingbuddy.data.replay import _session_bars
from tradingbuddy.data.snapshots import sha256 as file_sha256

HISTORICAL_BAR_AVAILABILITY = "historical_bar_end_assumption"


def load_approved_bars(
    snapshot: Path, *, symbol: str, feed: str, manifest_sha256: str | None = None
) -> tuple[pd.DataFrame, dict]:
    root = _check(snapshot)
    if not ({"exploration", "validation"} & set(root.parts)) or "approved" not in root.parts:
        raise ValueError("Replay requires an approved exploration or validation snapshot")
    manifest_path = root / "manifest.json"
    if _check(manifest_path) != manifest_path:
        raise ValueError("Approved replay manifest must be a file at the snapshot root")
    raw_manifest = manifest_path.read_bytes()
    if manifest_sha256 is not None and sha256(raw_manifest).hexdigest() != manifest_sha256:
        raise ValueError("Snapshot manifest does not match the frozen approval")
    manifest = json.loads(raw_manifest)
    if manifest["symbol"] != symbol or manifest["feed"] != feed:
        raise ValueError("Snapshot symbol or feed mismatch")
    if manifest["adjustment"] != "raw":
        raise ValueError("Replay requires raw bars")
    if manifest["status"] != "complete":
        raise ValueError("Incomplete snapshot cannot enter validation or screening")
    checksums = manifest["checksums"]
    expected_checksum = sha256(json.dumps(checksums, sort_keys=True).encode()).hexdigest()
    if expected_checksum != manifest["checksum"]:
        raise ValueError("Manifest checksum mismatch")

    files = checked_files(root / "normalized")
    expected = {name for name in checksums if name.startswith("normalized/")}
    names = {file.relative_to(root).as_posix() for file in files}
    if names != expected or len(names) != len(files):
        raise ValueError("Unregistered or missing normalized page")
    if not files:
        raise ValueError("Snapshot contains no bars")

    # Validate all registered paths before opening any page or companion file.
    registered = []
    for name in checksums:
        path = root / name
        if (
            not path.is_relative_to(root)
            or path.relative_to(root).as_posix() != name
            or _check(path) != path
        ):
            raise ValueError("Unsafe approved replay snapshot path")
        registered.append((name, path))
    for name, path in registered:
        if name not in names and file_sha256(path) != checksums[name]:
            raise ValueError("Snapshot companion checksum mismatch")

    pages = []
    for file in files:
        raw = file.read_bytes()
        name = file.relative_to(root).as_posix()
        if sha256(raw).hexdigest() != checksums[name]:
            raise ValueError("Normalized replay page checksum disagrees with the manifest")
        pages.append(pd.read_parquet(BytesIO(raw)))
    frame = pd.concat(pages, ignore_index=True)
    if frame.empty:
        raise ValueError("Snapshot contains no bars")
    if (
        set(frame.symbol) != {symbol}
        or set(frame.feed) != {feed}
        or set(frame.adjustment) != {"raw"}
    ):
        raise ValueError("Mixed or incorrect replay series")
    check_historical_bar_clock(frame)
    return frame, manifest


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
        "retrieval_time",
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
        or not frame.bar_start.eq(frame.bar_start.dt.floor("min")).all()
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
    retrieval = frame.retrieval_time
    if isinstance(retrieval.dtype, pd.DatetimeTZDtype) and str(retrieval.dtype.tz) == "UTC":
        retrieved_at = retrieval
    else:
        values = retrieval.astype("string")
        if not values.str.endswith(("Z", "+00:00")).fillna(False).all():
            raise ValueError("Approved replay retrieval time must contain explicit UTC timestamps")
        retrieved_at = pd.to_datetime(values, format="ISO8601", utc=True, errors="coerce")
    if retrieved_at.isna().any():
        raise ValueError("Approved replay retrieval time must contain explicit UTC timestamps")
    if not (frame.bar_end.le(retrieved_at) & retrieved_at.le(pd.Timestamp.now(tz="UTC"))).all():
        raise ValueError(
            "Approved replay retrieval time is outside bar completion and verification"
        )
    if not frame.regular_session.eq(True).fillna(False).all():
        raise ValueError("Approved replay snapshot has rows outside the regular session")
    local_dates = frame.bar_start.dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d")
    if not frame.session_date.eq(local_dates).fillna(False).all():
        raise ValueError("Approved replay timestamp and New York session date disagree")
