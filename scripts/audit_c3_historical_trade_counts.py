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
FIRST_OPENING = Path("data/quarantine/alpaca-readiness/first-eligible-opening")
FIRST_SESSION = "2026-12-01"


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


def snapshot_counts(snapshot, checksum, request, expected, completed_at, checked_at):
    manifest_bytes = checked(snapshot / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    times = [timestamp({"t": page["retrieval_time_utc"]}) for page in manifest["pages"]]
    if times != sorted(times) or (times and times[0] <= completed_at):
        raise ValueError("SPY page receipts disagree with the session clock")
    if times and times[-1] > checked_at:
        return {"status": "not_observed", "reason": "snapshot_pages_after_check"}, None
    if (
        not times
        or manifest["vendor"] != "alpaca"
        or manifest["snapshot_id"] != snapshot.name
        or manifest["checksum"] != checksum
        or manifest["request_parameters"] != request
        or (manifest["symbol"], manifest["feed"], manifest["adjustment"], manifest["kind"])
        != (SYMBOL, "sip", "raw", "bars")
        or verify_snapshot(snapshot) != manifest
    ):
        raise ValueError("Registered SPY snapshot provenance disagrees")
    evidence = {
        "status": "observed",
        "snapshot_checksum": manifest["checksum"],
        "manifest_sha256": sha256(manifest_bytes).hexdigest(),
        "page_receipts_utc": [at.isoformat() for at in times],
    }
    return evidence, raw_counts(snapshot, manifest, set(expected))


def full_session_counts(root, market, expected, checked_at):
    if market.close > checked_at:
        return {"status": "pending"}, None
    day = market.Index.date().isoformat()
    folder = checked(root / ARCHIVE / day / SYMBOL)
    marker = checked(folder / "snapshot.json")
    if not marker.is_file():
        return {"status": "not_observed", "reason": "snapshot_marker_absent"}, None
    marker_bytes = marker.read_bytes()
    registration = json.loads(marker_bytes)
    snapshot = checked(root / registration["path"])
    if snapshot.parent != folder:
        raise ValueError("Registered SPY snapshot is outside the symbol directory")
    evidence, counts = snapshot_counts(
        snapshot,
        registration["checksum"],
        bar_parameters(SYMBOL, "sip", day, day),
        expected,
        market.close,
        checked_at,
    )
    if counts is not None:
        evidence["marker_sha256"] = sha256(marker_bytes).hexdigest()
    return evidence, counts


def session_counts(root, market, checked_at):
    expected = pd.date_range(market.open, market.close, freq="min", inclusive="left")
    evidence, counts = full_session_counts(root, market, expected, checked_at)
    if counts is None:
        return evidence
    windows = {
        "opening_checkpoint": market.open + HALF_HOUR,
        "late_checkpoint": market.close - HALF_HOUR,
        "regular_session_close": market.close,
    }
    return {
        **evidence,
        "windows": {
            name: {
                "event_cutoff_utc": end.isoformat(),
                **summarize(counts, expected[expected < end]),
            }
            for name, end in windows.items()
        },
    }


def opening_counts(root, expected, end, checked_at):
    if end > checked_at:
        return {"status": "pending"}, None
    reports = sorted(checked(root / FIRST_OPENING).glob(f"{FIRST_SESSION}-*/opening-window.json"))
    if not reports:
        return {"status": "not_observed", "reason": "opening_snapshot_reference_absent"}, None
    if len(reports) != 1:
        raise ValueError("Expected one archived first-opening SPY report")
    (report,) = reports
    raw = checked(report).read_bytes()
    recorded = json.loads(raw)
    if (
        recorded["session_date_et"] != FIRST_SESSION
        or timestamp({"t": recorded["model_cutoff_utc"]}) != end
    ):
        raise ValueError("First-opening report scope disagrees")
    source = recorded["feeds"]["sip"][SYMBOL]
    snapshot = checked(root / source["snapshot"])
    if snapshot.parent != report.parent:
        raise ValueError("First-opening snapshot is outside its registered directory")
    request = {
        **bar_parameters(SYMBOL, "sip", FIRST_SESSION, FIRST_SESSION),
        "end": (end - pd.Timedelta(nanoseconds=1)).isoformat(),
    }
    evidence, counts = snapshot_counts(
        snapshot, source["snapshot_checksum"], request, expected, end, checked_at
    )
    if counts is not None:
        if evidence["manifest_sha256"] != source["manifest_sha256"]:
            raise ValueError("First-opening snapshot manifest changed after registration")
        evidence["opening_report_sha256"] = sha256(raw).hexdigest()
    return evidence, counts


def compare_opening_minutes(early, full, minutes):
    exact, changed, unknown = 0, [], []
    for stamp in minutes:
        first, later = early.get(stamp), full.get(stamp)
        if type(first) is not int or type(later) is not int or first < 0 or later < 0:
            unknown.append(stamp.isoformat())
        elif first == later:
            exact += 1
        else:
            changed.append(stamp.isoformat())
    return {
        "exact_count_minutes": exact,
        "changed_count_minutes_utc": changed,
        "unpaired_minutes_utc": unknown,
    }


def compare_first_opening(root, checked_at):
    (market,) = schedule(FIRST_SESSION, FIRST_SESSION).itertuples()
    end = market.open + HALF_HOUR
    expected = pd.date_range(market.open, market.close, freq="min", inclusive="left")
    minutes = expected[expected < end]
    earlier, early_counts = opening_counts(root, minutes, end, checked_at)
    later, later_counts = full_session_counts(root, market, expected, checked_at)
    result = {
        "scope": "c3_first_opening_sip_trade_count_comparison",
        "session_date_et": FIRST_SESSION,
        "underlying": SYMBOL,
        "feed": "sip",
        "evidence_as_of_utc": checked_at.isoformat(),
        "opening_event_cutoff_utc": end.isoformat(),
        "late_event_cutoff_utc": (market.close - HALF_HOUR).isoformat(),
        "opening_snapshot": earlier,
        "end_of_day_snapshot": later,
    }
    if early_counts is not None:
        earlier["opening_counts"] = summarize(early_counts, minutes)
    if later_counts is not None:
        later["opening_counts"] = summarize(later_counts, minutes)
    if early_counts is not None and later_counts is not None:
        result["comparison"] = compare_opening_minutes(early_counts, later_counts, minutes)
    return result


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
    parser.add_argument("--compare-first-opening", action="store_true")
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
        result = (
            compare_first_opening(root, checked_at)
            if args.compare_first_opening
            else audit(root, checked_at)
        )
        if args.retain:
            stamp = f"{checked_at:%Y%m%dT%H%M%S.%f}{checked_at.nanosecond:03d}Z"
            prefix = "first-opening-" if args.compare_first_opening else ""
            publish(checked(root / REPORT_DIR / f"{prefix}{stamp}.json"), result)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
