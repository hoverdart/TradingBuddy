"""Immutable per-fetch snapshots with original response bytes and page-level provenance."""

import gzip
import hashlib
import json
import os
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import uuid4

import pandas as pd

from tradingbuddy.data.access import _check, checked_files
from tradingbuddy.data.alpaca import HistoricalClient, Page
from tradingbuddy.data.calendar import schedule


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(payload, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink()


def normalize(page: Page, kind: str, symbol: str, feed: str, adjustment: str) -> pd.DataFrame:
    data = page.payload.get(kind)
    if data is None:
        raise ValueError(f"Missing response field: {kind}")
    if not isinstance(data, dict):
        raise ValueError(f"Unexpected {kind} response shape")
    digest = hashlib.sha256(page.body).hexdigest()
    if kind == "corporate_actions":
        rows = []
        for action_type, actions in data.items():
            if not isinstance(actions, list):
                raise ValueError("Unexpected corporate action group")
            for action in actions:
                if action.get("symbol") != symbol:
                    raise ValueError("Unexpected corporate action symbol")
                rows.append(
                    {
                        "symbol": symbol,
                        "action_type": action_type,
                        "action_json": json.dumps(action, sort_keys=True),
                        "vendor_response_hash": digest,
                        "retrieval_time": page.retrieved_at,
                    }
                )
        return pd.DataFrame(
            rows,
            columns=[
                "symbol",
                "action_type",
                "action_json",
                "vendor_response_hash",
                "retrieval_time",
            ],
        )
    if set(data) - {symbol}:
        raise ValueError("Unexpected symbol in single-symbol response")
    records = data.get(symbol, [])
    if records is None:
        records = []
    if not isinstance(records, list):
        raise ValueError("Unexpected record list")
    columns = (
        {"t": "event_time", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"}
        if kind == "bars"
        else {"t": "event_time", "bp": "bid", "ap": "ask", "bs": "bid_size", "as": "ask_size"}
    )
    frame = pd.DataFrame(records)
    if frame.empty:
        frame = pd.DataFrame(columns=list(columns))
    if set(columns) - set(frame.columns):
        raise ValueError("Required market fields missing")
    frame = frame.rename(columns=columns)
    for field in columns.values():
        if field != "event_time":
            frame[field] = pd.to_numeric(frame[field], errors="coerce")
    timestamps = frame["event_time"]
    if any(pd.Timestamp(value).tz is None for value in timestamps):
        raise ValueError("Vendor timestamp missing timezone")
    frame["event_time"] = pd.to_datetime(timestamps, utc=True, format="ISO8601")
    frame["session_date"] = (
        frame["event_time"].dt.tz_convert("America/New_York").dt.date.astype(str)
    )
    frame["symbol"], frame["feed"], frame["adjustment"] = symbol, feed, adjustment
    frame["vendor_response_hash"] = digest
    frame["retrieval_time"] = page.retrieved_at
    frame["received_time"] = None  # Historical API cannot establish original receipt latency.
    if kind == "bars":
        frame["bar_start"] = frame["event_time"]
        frame["bar_end"] = frame["event_time"] + pd.Timedelta(minutes=1)
        frame["available_at"] = frame["bar_end"]
        frame["availability_basis"] = "historical_bar_end_assumption"
    else:
        # Quotes are used for spread measurement, not replay decisions.
        frame["available_at"] = pd.NaT
        frame["availability_basis"] = "unknown_historical_receipt_not_replay_eligible"
    frame["regular_session"] = False
    if not frame.empty:
        sessions = schedule(frame.session_date.min(), frame.session_date.max())
        bounds = {str(index.date()): row for index, row in sessions.iterrows()}
        for day, indices in frame.groupby("session_date").groups.items():
            if day in bounds:
                row = bounds[day]
                ts = frame.loc[indices, "event_time"]
                frame.loc[indices, "regular_session"] = (ts >= row.open) & (ts < row.close)
    return frame


def fetch_snapshot(
    client: HistoricalClient,
    root: Path,
    kind: str,
    params: dict[str, Any],
    *,
    roles: list[str] | None = None,
) -> Path:
    _check(root, collection=True)
    if "quarantine" not in root.resolve().parts:
        raise ValueError("collection snapshots must remain in quarantine")
    symbol = params["symbols"]
    if not isinstance(symbol, str) or not symbol.isalnum():
        raise ValueError("exactly one alphanumeric symbol per snapshot")
    destination = root / f"{kind}-{symbol}-{uuid4().hex}"
    destination.mkdir(parents=True, exist_ok=False)
    raw, normalized = destination / "raw", destination / "normalized"
    raw.mkdir()
    normalized.mkdir()
    manifest = {
        "snapshot_id": destination.name,
        "retrieval_time_utc": datetime.now(UTC).isoformat(),
        "vendor": "alpaca",
        "symbol": symbol,
        "feed": params.get("feed", "not_applicable"),
        "date_bounds": {"start": params["start"], "end": params["end"]},
        "timezone": "UTC",
        "session_timezone": "America/New_York",
        "adjustment": params.get("adjustment", "not_applicable"),
        "request_parameters": params,
        "record_count": 0,
        "regular_session_record_count": 0,
        "sdk_version": version("alpaca-py"),
        "transport": "requests_original_response_bytes",
        "transport_version": version("requests"),
        "calendar_version": version("exchange-calendars"),
        "kind": kind,
        "roles": roles or [],
        "status": "incomplete",
        "pages": [],
        "availability_note": "Bar-end assumption only; historical receipt latency unavailable",
    }
    files = {}
    try:
        for index, page in enumerate(client.pages(kind, params)):
            # Quote payloads dominate storage. Keep their exact response bytes
            # in a lossless archive, with the on-disk file hashed as usual.
            original = raw / (f"{index:06}.json.gz" if kind == "quotes" else f"{index:06}.json")
            with original.open("xb") as stream:
                if kind == "quotes":
                    stream.write(gzip.compress(page.body, compresslevel=1, mtime=0))
                else:
                    stream.write(page.body)
            files[str(original.relative_to(destination))] = sha256(original)
            frame = normalize(page, kind, symbol, manifest["feed"], manifest["adjustment"])
            parquet = normalized / f"{index:06}.parquet"
            frame.to_parquet(parquet, index=False)
            files[str(parquet.relative_to(destination))] = sha256(parquet)
            manifest["record_count"] += len(frame)
            manifest["regular_session_record_count"] += int(
                frame.get("regular_session", pd.Series(dtype=bool)).sum()
            )
            manifest["pages"].append(
                {
                    "request_parameters": page.parameters,
                    "retrieval_time_utc": page.retrieved_at,
                    "record_count": len(frame),
                    "raw_file": str(original.relative_to(destination)),
                }
            )
        manifest["status"] = "complete"
    finally:
        manifest["checksums"] = files
        manifest["checksum"] = hashlib.sha256(
            json.dumps(files, sort_keys=True).encode()
        ).hexdigest()
        write_json(destination / "manifest.json", manifest)
    return destination


def verify_snapshot(path: Path) -> dict[str, Any]:
    root = _check(path, collection=True)
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest["status"] != "complete":
        raise ValueError("Incomplete snapshot cannot enter validation or screening")
    checksums = manifest["checksums"]
    expected = hashlib.sha256(json.dumps(checksums, sort_keys=True).encode()).hexdigest()
    if expected != manifest["checksum"]:
        raise ValueError("Manifest checksum mismatch")
    # Every normalized page must be registered, not merely the same total row count.
    actual_normalized = {
        str(file.relative_to(root)) for file in checked_files(root / "normalized", collection=True)
    }
    expected_normalized = {name for name in checksums if name.startswith("normalized/")}
    if actual_normalized != expected_normalized:
        raise ValueError("Unregistered or missing normalized page")
    for name, checksum in checksums.items():
        target = _check(root / name, collection=True)
        if not target.is_relative_to(root) or sha256(target) != checksum:
            raise ValueError("Snapshot checksum mismatch or unsafe path")
    return manifest
