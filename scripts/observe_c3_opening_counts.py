"""Capture and compare the opening SPY SIP count before the C3 late checkpoint."""

import argparse
import fcntl
import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_c3_historical_trade_counts import (
    REPORT_DIR,
    checked,
    compare_opening_minutes,
    full_session_counts,
    snapshot_counts,
    summarize,
)
from audit_c3_mark_receipts import HALF_HOUR, SYMBOL
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from public_http_receipt import now_utc

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import SnapshotReuse, bar_parameters
from tradingbuddy.research.registration import publish

SESSIONS = tuple(date(2026, 12, day) for day in range(7, 12))
ROLE = "c3_opening_sip_count_before_late_checkpoint"
DELAY = timedelta(minutes=15)
SCHEDULED_DELAY = timedelta(minutes=17)


def opening_request(session, end):
    return {
        **bar_parameters(SYMBOL, "sip", str(session), str(session)),
        "end": (end - pd.Timedelta(nanoseconds=1)).isoformat(),
    }


def capture(folder, expected, end, cutoff, request, client):
    folder.mkdir(parents=True, exist_ok=True)
    marker = checked(folder / "snapshot.json")
    with checked(folder / "capture.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if marker.exists():
            return
        if not end + DELAY <= pd.Timestamp(now_utc()) < cutoff:
            raise ValueError(
                "The opening SIP capture requires a completed delayed window before the late cutoff"
            )
        reuse = SnapshotReuse(folder, resume=True)
        snapshot = checked(reuse.get(client, "bars", request, roles=[ROLE]))
        raw_manifest = checked(snapshot / "manifest.json").read_bytes()
        checksum = json.loads(raw_manifest)["checksum"]
        ready = pd.Timestamp(now_utc())
        evidence, counts = snapshot_counts(snapshot, checksum, request, expected, end, ready)
        if counts is None or evidence["manifest_sha256"] != sha256(raw_manifest).hexdigest():
            raise ValueError("Opening SIP snapshot changed before registration")
        publish(
            marker,
            {
                "snapshot_id": snapshot.name,
                "snapshot_checksum": checksum,
                "manifest_sha256": evidence["manifest_sha256"],
                "registered_at_utc": ready.isoformat(),
            },
        )


def opening_receipt(folder, expected, end, late, checked_at, request):
    marker = checked(folder / "snapshot.json")
    if not marker.exists():
        if checked_at < end + SCHEDULED_DELAY:
            return {"status": "pending"}, None
        return {"status": "not_observed", "reason": "snapshot_marker_absent"}, None
    raw = marker.read_bytes()
    entry = json.loads(raw)
    registered = timestamp({"t": entry["registered_at_utc"]})
    if registered > checked_at:
        return {"status": "not_observed", "reason": "snapshot_registered_after_check"}, None
    snapshot = checked(folder / entry["snapshot_id"])
    if snapshot.parent != folder:
        raise ValueError("Opening SIP snapshot is outside its session directory")
    evidence, counts = snapshot_counts(
        snapshot, entry["snapshot_checksum"], request, expected, end, registered
    )
    if counts is None or evidence["manifest_sha256"] != entry["manifest_sha256"]:
        raise ValueError("Opening SIP receipt disagrees with its registration")
    return {
        **evidence,
        "registered_at_utc": registered.isoformat(),
        "registered_by_late_cutoff": registered <= late,
        "marker_sha256": sha256(raw).hexdigest(),
        "opening_counts": summarize(counts, expected),
    }, counts


def audit(root, session, *, client=None, as_of=None):
    (market,) = schedule(str(session), str(session)).itertuples()
    end, late = market.open + HALF_HOUR, market.close - HALF_HOUR
    expected = pd.date_range(market.open, market.close, freq="min", inclusive="left")
    minutes = expected[expected < end]
    request = opening_request(session, end)
    folder = checked(root / REPORT_DIR / "prospective" / str(session))
    if client is not None:
        capture(folder, minutes, end, late, request, client)
    checked_at = pd.Timestamp(now_utc()) if as_of is None else as_of
    opening, early_counts = opening_receipt(folder, minutes, end, late, checked_at, request)
    later, later_counts = full_session_counts(root, market, expected, checked_at)
    report = {
        "scope": "c3_prospective_sip_opening_trade_count",
        "session_date_et": str(session),
        "symbol": SYMBOL,
        "feed": "sip",
        "evidence_as_of_utc": checked_at.isoformat(),
        "opening_event_cutoff_utc": end.isoformat(),
        "scheduled_capture_at_utc": (end + SCHEDULED_DELAY).isoformat(),
        "late_event_cutoff_utc": late.isoformat(),
        "opening_snapshot": opening,
        "end_of_day_snapshot": later,
    }
    if later_counts is not None:
        later["opening_counts"] = summarize(later_counts, minutes)
    if early_counts is not None and later_counts is not None:
        report["comparison"] = compare_opening_minutes(early_counts, later_counts, minutes)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, choices=SESSIONS, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fetch", action="store_true")
    mode.add_argument("--as-of", type=lambda value: timestamp({"t": value}))
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing forward archive")
        if args.as_of is not None and args.as_of > pd.Timestamp(now_utc()):
            raise ValueError("The archive check requires a current or earlier clock")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(root, args.session, client=client, as_of=args.as_of)
        if args.retain:
            folder = root / REPORT_DIR / "prospective" / str(args.session)
            at = timestamp({"t": report["evidence_as_of_utc"]})
            stamp = f"{at:%Y%m%dT%H%M%S.%f}{at.nanosecond:03d}Z"
            publish(checked(folder / f"report-{stamp}.json"), report)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
