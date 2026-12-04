"""Compare verified initial IEX opening bars with a later raw IEX snapshot."""

import argparse
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from check_iex_opening_availability import checked_path, verification_status
from check_sector_data_pilot import archived_pages, market_rows, timestamp
from probe_alpaca_stream import (
    FEED,
    MINUTE,
    MODEL_MINUTES,
    SYMBOLS,
    opening_archive,
    opening_bounds,
)
from verify_alpaca_stream import parse_utc, read_attempt, safe_read

from buddycore.contracts import Bar
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/iex-opening-bar-versions-v1")
OHLCV = {"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"}
FIELDS = {**OHLCV, "n": "trade_count", "vw": "vwap"}


def historical_request(opening):
    return {
        "symbols": ",".join(SYMBOLS),
        "feed": FEED,
        "adjustment": "raw",
        "asof": "-",
        "timeframe": "1Min",
        "start": opening.isoformat(),
        "end": (opening + (MODEL_MINUTES - 1) * MINUTE).isoformat(),
        "sort": "asc",
        "limit": 10000,
    }


def bar_fields(stamp, row):
    values = {name: row.get(key) for key, name in FIELDS.items()}
    for name, value in values.items():
        if value is None and name not in OHLCV.values():
            continue
        if type(value) not in (int, Decimal) or not Decimal(value).is_finite() or value < 0:
            raise ValueError(f"Invalid {name} in IEX bar")
    Bar(start=stamp, end=stamp + MINUTE, **{name: values[name] for name in OHLCV.values()})
    return values


def captured_rows(frames, availability):
    rows = {}
    for line in frames.splitlines():
        raw = json.loads(line)["raw"]
        for row in json.loads(raw, parse_float=Decimal):
            if row["T"] != "b":
                continue
            key = (row["S"], timestamp(row))
            if key in availability:
                if key in rows:
                    raise ValueError("Duplicate stream bar in verified opening window")
                rows[key] = bar_fields(key[1], row)
    if rows.keys() != availability.keys():
        raise ValueError("Raw stream minutes disagree with verified observations")
    return rows


def historical_rows(pages, expected):
    grouped = market_rows(pages, "bars", symbols=SYMBOLS)
    rows = {}
    for symbol, group in grouped.items():
        for stamp, row in group:
            key = (symbol, stamp)
            if key not in expected or key in rows:
                raise ValueError("Unexpected or duplicate historical IEX opening bar")
            rows[key] = bar_fields(stamp, row)
    return rows


def compare(stream, historical, availability):
    result = {}
    for symbol in SYMBOLS:
        field_counts = {name: dict(equal=0, different=0, unavailable=0) for name in FIELDS.values()}
        changed, missing = [], []
        exact_ohlcv = 0
        for key, first in sorted(stream.items()):
            if key[0] != symbol:
                continue
            minute = key[1].isoformat()
            if key not in historical:
                missing.append(minute)
                continue
            later = historical[key]
            differences, unavailable = [], []
            for name, counts in field_counts.items():
                if first[name] is None or later[name] is None:
                    counts["unavailable"] += 1
                    unavailable.append(name)
                elif first[name] != later[name]:
                    counts["different"] += 1
                    differences.append(name)
                else:
                    counts["equal"] += 1
            if not (set(OHLCV.values()) & set(differences)):
                exact_ohlcv += 1
            if differences or unavailable:
                changed.append(
                    {
                        "bar_start_utc": minute,
                        "initial_available_at_utc": availability[key].isoformat(),
                        "different_fields": differences,
                        "unavailable_fields": unavailable,
                    }
                )
        result[symbol] = {
            "matched_minutes": sum(key[0] == symbol for key in historical),
            "missing_historical_minutes_utc": missing,
            "exact_ohlcv_matches": exact_ohlcv,
            "field_counts": field_counts,
            "minute_differences": changed,
        }
    return result


def audit(root, session, client=None):
    root = _check(root, collection=True)
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    parent = checked_path(opening_archive(root, session, MODEL_MINUTES))
    attempts = sorted(parent.glob(f"{FEED}-*"))
    if len(attempts) != 1:
        raise ValueError(f"Expected one full IEX opening capture, found {len(attempts)}")
    (attempt,) = attempts
    attempt = checked_path(attempt)
    check, observations = read_attempt(attempt, session, opening, deadline, minutes=MODEL_MINUTES)
    if (
        check["status"] != "verified"
        or verification_status(attempt, check, recover=False)["status"] != "verified"
    ):
        raise ValueError("A verified IEX capture and cutoff receipt are required")
    frames = safe_read(attempt / "frames.jsonl")
    if sha256(frames).hexdigest() != check["frames_sha256"]:
        raise ValueError("IEX stream frames changed after verification")
    availability = {(item.symbol, item.event_time): item.available_at for item in observations}
    stream = captured_rows(frames, availability)

    folder = checked_path(root / ARCHIVE / session.isoformat())
    source = checked_path(folder / "historical-bars.json")
    pages = archived_pages(source, "bars", historical_request(opening), client, parse_float=Decimal)
    historical = historical_rows(pages, stream)
    snapshot = safe_read(source)
    retrieved = [parse_utc(page["retrieved_at_utc"]) for page in json.loads(snapshot)["pages"]]
    if any(when <= deadline for when in retrieved) or retrieved != sorted(retrieved):
        raise ValueError("Historical retrieval must follow the capture and preserve page order")
    return {
        "scope": "initial_stream_and_later_historical_bar_fields",
        "session_date_et": session.isoformat(),
        "feed": FEED,
        "expected_minutes_per_symbol": MODEL_MINUTES,
        "stream_frames_sha256": check["frames_sha256"],
        "stream_manifest_sha256": check["manifest_sha256"],
        "historical_snapshot_sha256": sha256(snapshot).hexdigest(),
        "historical_page_receipts_utc": [when.isoformat() for when in retrieved],
        "symbols": compare(stream, historical, availability),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--fetch", action="store_true", help="Archive historical IEX bars if absent"
    )
    args = parser.parse_args()
    try:
        if datetime.now(UTC) <= opening_bounds(args.session, minutes=MODEL_MINUTES)[1]:
            raise ValueError("The IEX capture window is still open")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(args.root, args.session, client)
        folder = _check(args.root, collection=True) / ARCHIVE / args.session.isoformat()
        publish(checked_path(folder / "comparison.json"), report)
        print(json.dumps(report, indent=2))
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    return int(any(row["missing_historical_minutes_utc"] for row in report["symbols"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
