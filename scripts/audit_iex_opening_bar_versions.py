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


def historical_request(opening, *, symbols=SYMBOLS, minutes=MODEL_MINUTES, feed=FEED):
    return {
        "symbols": ",".join(symbols),
        "feed": feed,
        "adjustment": "raw",
        "asof": "-",
        "timeframe": "1Min",
        "start": opening.isoformat(),
        "end": (opening + (minutes - 1) * MINUTE).isoformat(),
        "sort": "asc",
        "limit": 10000,
    }


def bar_fields(stamp, row):
    values = {name: row.get(key) for key, name in FIELDS.items()}
    for name, value in values.items():
        if value is None and name not in OHLCV.values():
            continue
        if type(value) not in (int, Decimal) or not Decimal(value).is_finite() or value < 0:
            raise ValueError(f"Invalid {name} in stock minute bar")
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


def historical_rows(pages, expected, *, symbols=SYMBOLS, source="historical IEX opening bar"):
    grouped = market_rows(pages, "bars", symbols=symbols)
    rows = {}
    for symbol, group in grouped.items():
        for stamp, row in group:
            key = (symbol, stamp)
            if key not in expected or key in rows:
                raise ValueError(f"Unexpected or duplicate {source}")
            rows[key] = bar_fields(stamp, row)
    return rows


def version_differences(first, later):
    unavailable = [name for name in FIELDS.values() if first[name] is None or later[name] is None]
    return {
        "different_fields": [
            name
            for name in FIELDS.values()
            if name not in unavailable and first[name] != later[name]
        ],
        "unavailable_fields": unavailable,
    }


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
            fields = version_differences(first, historical[key])
            differences = fields["different_fields"]
            unavailable = fields["unavailable_fields"]
            for name, counts in field_counts.items():
                if name in unavailable:
                    counts["unavailable"] += 1
                elif name in differences:
                    counts["different"] += 1
                else:
                    counts["equal"] += 1
            if not (set(OHLCV.values()) & set(differences)):
                exact_ohlcv += 1
            if differences or unavailable:
                changed.append(
                    {
                        "bar_start_utc": minute,
                        "initial_available_at_utc": availability[key].isoformat(),
                        **fields,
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


def compare_revisions(revisions, frames, initial, historical):
    if revisions is None:
        return {"status": "updated_bar_channel_unobserved", "checkpoints": []}
    if revisions["receipt_status"] != "verified":
        raise ValueError("Verified updated-bar evidence is required")

    checkpoints = revisions["cutoffs"]
    expected = {
        (row["symbol"], row["event_time"], row["available_at"], row["revision_frame_sha256"])
        for checkpoint in checkpoints
        for row in checkpoint["applied_revisions"]
    }
    raw_revisions = {}
    for line in frames.splitlines():
        envelope = json.loads(line)
        received = parse_utc(envelope["received_at"]).isoformat()
        raw = envelope["raw"]
        digest = sha256(raw.encode()).hexdigest()
        for row in json.loads(raw, parse_float=Decimal):
            if row["T"] != "u":
                continue
            event = timestamp(row)
            identity = (row["S"], event.isoformat(), received, digest)
            if identity in expected:
                if identity in raw_revisions:
                    raise ValueError("Duplicate updated bar within the verified revision frame")
                raw_revisions[identity] = bar_fields(event, row)
    if raw_revisions.keys() != expected:
        raise ValueError("Raw revision frames disagree with the verified projections")

    result = []
    for checkpoint in checkpoints:
        matches = []
        for revision in checkpoint["applied_revisions"]:
            symbol = revision["symbol"]
            event_time = revision["event_time"]
            available = revision["available_at"]
            identity = (symbol, event_time, available, revision["revision_frame_sha256"])
            key = (symbol, parse_utc(event_time))
            comparison = {"status": "historical_minute_missing"}
            if key in historical:
                comparison = {
                    "status": "compared",
                    "initial_to_history": version_differences(initial[key], historical[key]),
                    "revision_to_history": version_differences(
                        raw_revisions[identity], historical[key]
                    ),
                }
            matches.append({**revision, **comparison})
        result.append(
            {
                "cutoff_at_utc": checkpoint["cutoff_at_utc"],
                "revisions": matches,
                "unresolved_minutes": checkpoint["unresolved_minutes"],
            }
        )
    return {"status": "verified", "checkpoints": result}


def audit(root, session, client=None, *, include_revisions=False):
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
    report = {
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
    if include_revisions:
        report["revisions_vs_history"] = compare_revisions(
            check.get("bar_revisions"), frames, stream, historical
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--fetch", action="store_true", help="Archive historical IEX bars if absent"
    )
    parser.add_argument(
        "--compare-revisions", action="store_true", help="Retain a separate updated-bar comparison"
    )
    args = parser.parse_args()
    try:
        if datetime.now(UTC) <= opening_bounds(args.session, minutes=MODEL_MINUTES)[1]:
            raise ValueError("The IEX capture window is still open")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(args.root, args.session, client, include_revisions=args.compare_revisions)
        folder = _check(args.root, collection=True) / ARCHIVE / args.session.isoformat()
        filename = "revision-comparison.json" if args.compare_revisions else "comparison.json"
        publish(checked_path(folder / filename), report)
        print(json.dumps(report, indent=2))
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    return int(any(row["missing_historical_minutes_utc"] for row in report["symbols"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
