"""Audit trade-count coverage in the registered forward SPY SIP snapshots."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_c3_mark_receipts import HALF_HOUR, SYMBOL
from audit_c3_quote_cadence import REFERENCE_END, REFERENCE_START
from check_forward_coverage import ARCHIVE, DEFAULT_ROOT
from check_sector_data_pilot import timestamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import verify_snapshot
from tradingbuddy.research.registration import publish

REPORT_DIR = Path("data/quarantine/c3-historical-sip-counts-v1")


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("SPY snapshot evidence path contains a symlink")
    return path


def raw_counts(snapshot, manifest, expected):
    request = manifest["request_parameters"]
    parameters, seen, counts = request, set(), {}
    pages = manifest["pages"]
    for index, page in enumerate(pages):
        name = f"raw/{index:06}.json"
        if page["raw_file"] != name or page["request_parameters"] != parameters:
            raise ValueError("Unexpected raw SPY page sequence")
        raw = checked(snapshot / name).read_bytes()
        if sha256(raw).hexdigest() != manifest["checksums"][name]:
            raise ValueError("SPY page bytes changed after verification")
        payload = json.loads(raw)
        batch = payload["bars"]
        if batch is None:
            batch = {}
        if not isinstance(batch, dict) or set(batch) - {SYMBOL}:
            raise ValueError("Unexpected symbols in the raw SPY page")
        rows = batch.get(SYMBOL, [])
        if not isinstance(rows, list) or len(rows) != page["record_count"]:
            raise ValueError("Raw SPY page length differs from its manifest")
        for row in rows:
            event = timestamp(row)
            if event not in expected or event in counts:
                raise ValueError("SPY snapshot contains a duplicate or off-grid minute")
            counts[event] = row.get("n")
        token = payload["next_page_token"]
        terminal = index + 1 == len(pages)
        if terminal != (token is None or token == "") or (
            not terminal and (not isinstance(token, str) or token in seen)
        ):
            raise ValueError("Incomplete or repeated SPY pagination")
        if not terminal:
            seen.add(token)
            parameters = {**request, "page_token": token}
    if (
        len(counts) != manifest["record_count"]
        or len(counts) != manifest["regular_session_record_count"]
    ):
        raise ValueError("SPY count minutes disagree with the snapshot manifest")
    return counts


def summarize(counts, minutes):
    missing_bars = [stamp.isoformat() for stamp in minutes if stamp not in counts]
    missing_counts, invalid, observed = [], [], []
    for stamp in minutes:
        if stamp not in counts:
            continue
        value = counts[stamp]
        if value is None:
            missing_counts.append(stamp.isoformat())
        elif type(value) is not int or value < 0:
            invalid.append(stamp.isoformat())
        else:
            observed.append(value)
    result = {
        "expected_minutes": len(minutes),
        "minutes_with_valid_counts": len(observed),
        "missing_bar_minutes_utc": missing_bars,
        "missing_count_minutes_utc": missing_counts,
        "invalid_count_minutes_utc": invalid,
    }
    if observed:
        key = "reported_trades" if len(observed) == len(minutes) else "reported_trade_subtotal"
        result[key] = sum(observed)
    return result


def session_counts(root, market, checked_at):
    if market.close > checked_at:
        return {"status": "pending"}
    day = market.Index.date().isoformat()
    folder = checked(root / ARCHIVE / day / SYMBOL)
    marker = checked(folder / "snapshot.json")
    if not marker.is_file():
        return {"status": "not_observed", "reason": "snapshot_marker_absent"}
    marker_bytes = marker.read_bytes()
    registration = json.loads(marker_bytes)
    snapshot = checked(root / registration["path"])
    if snapshot.parent != folder:
        raise ValueError("Registered SPY snapshot is outside the symbol directory")
    manifest_bytes = checked(snapshot / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    times = [timestamp({"t": page["retrieval_time_utc"]}) for page in manifest["pages"]]
    if times != sorted(times) or (times and times[0] <= market.close):
        raise ValueError("SPY page receipts disagree with the session clock")
    if times and times[-1] > checked_at:
        return {"status": "not_observed", "reason": "snapshot_pages_after_check"}
    if (
        not times
        or manifest["vendor"] != "alpaca"
        or manifest["snapshot_id"] != snapshot.name
        or manifest["checksum"] != registration["checksum"]
        or manifest["request_parameters"] != bar_parameters(SYMBOL, "sip", day, day)
        or (manifest["symbol"], manifest["feed"], manifest["adjustment"], manifest["kind"])
        != (SYMBOL, "sip", "raw", "bars")
        or verify_snapshot(snapshot) != manifest
    ):
        raise ValueError("Registered SPY snapshot provenance disagrees")
    expected = pd.date_range(market.open, market.close, freq="min", inclusive="left")
    counts = raw_counts(snapshot, manifest, set(expected))
    windows = {
        "opening_checkpoint": market.open + HALF_HOUR,
        "late_checkpoint": market.close - HALF_HOUR,
        "regular_session_close": market.close,
    }
    return {
        "status": "observed",
        "snapshot_checksum": manifest["checksum"],
        "manifest_sha256": sha256(manifest_bytes).hexdigest(),
        "marker_sha256": sha256(marker_bytes).hexdigest(),
        "page_receipts_utc": [at.isoformat() for at in times],
        "windows": {
            name: {
                "event_cutoff_utc": end.isoformat(),
                **summarize(counts, expected[expected < end]),
            }
            for name, end in windows.items()
        },
    }


def audit(root, checked_at):
    return {
        "scope": "c3_historical_sip_bar_trade_count_coverage",
        "underlying": SYMBOL,
        "feed": "sip",
        "evidence_as_of_utc": checked_at.isoformat(),
        "original_market_receipt_times": "unobserved",
        "sessions": {
            market.Index.date().isoformat(): session_counts(root, market, checked_at)
            for market in schedule(REFERENCE_START, REFERENCE_END).itertuples()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=lambda value: timestamp({"t": value}))
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing forward archive")
        now = pd.Timestamp.now(tz="UTC")
        checked_at = args.as_of if args.as_of is not None else now
        if checked_at > now:
            raise ValueError("The archive check requires a current or earlier clock")
        result = audit(root, checked_at)
        if args.retain:
            stamp = f"{checked_at:%Y%m%dT%H%M%S.%f}{checked_at.nanosecond:03d}Z"
            publish(checked(root / REPORT_DIR / f"{stamp}.json"), result)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
