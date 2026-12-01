"""Capture a second raw SIP snapshot for review after a verified partial response."""

import argparse
import fcntl
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256 as hash_bytes
from pathlib import Path

from check_forward_coverage import ARCHIVE as ORIGINAL_ARCHIVE
from check_forward_coverage import DEFAULT_ROOT
from check_forward_health import archive_path

from tradingbuddy.data.access import _check, load_collection
from tradingbuddy.data.alpaca import Credentials, FetchError, HistoricalClient, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import SnapshotReuse, bar_parameters
from tradingbuddy.data.snapshots import sha256, verify_snapshot
from tradingbuddy.data.validate import validate_bars
from tradingbuddy.research.registration import publish

RETRIEVAL_ARCHIVE = Path("data/quarantine/forward-bar-gap-retrievals")
ROLES = ["forward_bar_gap_independent_retrieval"]
SYMBOLS = ("XLF", "SPY")


def grid(snapshot, request, day):
    manifest_path = snapshot / "manifest.json"
    if _check(manifest_path, collection=True) != manifest_path:
        raise ValueError("Unexpected snapshot manifest path")
    manifest = verify_snapshot(snapshot)
    symbol = request["symbols"]
    if manifest["request_parameters"] != request or (
        manifest["symbol"],
        manifest["feed"],
        manifest["adjustment"],
    ) != (symbol, "sip", "raw"):
        raise ValueError("Historical snapshot request provenance mismatch")
    bars = load_collection(snapshot / "normalized")
    if len(bars) != manifest["record_count"]:
        raise ValueError("Snapshot row count does not match the manifest")
    regular = bars.loc[bars["regular_session"]]
    if (bars["symbol"].ne(symbol) | bars["feed"].ne("sip") | bars["adjustment"].ne("raw")).any():
        raise ValueError("Unexpected symbol, feed, or adjustment in bar rows")
    if (
        len(regular) != manifest["regular_session_record_count"]
        or regular.session_date.ne(day).any()
    ):
        raise ValueError("Regular-session rows do not match the manifest")
    quality = validate_bars(regular, day, day)
    if not quality["quality_pass"] or quality["zero_volume"]:
        raise ValueError("Invalid or ambiguous regular-session bar rows")
    return manifest, {
        "expected": quality["expected_minutes"],
        "present": quality["present_minutes"],
        "missing": quality["missing_minutes"],
    }


def inspect_original(root, original, day, symbol):
    source = original / day / symbol
    marker = source / "snapshot.json"
    if not marker.is_file():
        return None
    if _check(marker, collection=True) != marker:
        raise ValueError("Unexpected registered snapshot marker path")
    raw = marker.read_bytes()
    marker_hash = hash_bytes(raw).hexdigest()
    record = json.loads(raw)
    snapshot = root / record["path"]
    if _check(snapshot, collection=True) != snapshot or snapshot.parent != source:
        raise ValueError("Original snapshot is outside its symbol directory")
    request = bar_parameters(symbol, "sip", day, day)
    manifest, coverage = grid(snapshot, request, day)
    if manifest["checksum"] != record["checksum"]:
        raise ValueError("Original snapshot checksum does not match its marker")
    if not coverage["missing"]:
        return None
    return marker, {
        "snapshot": str(snapshot.relative_to(root)),
        "snapshot_checksum": manifest["checksum"],
        "marker": str(marker.relative_to(root)),
        "marker_sha256": marker_hash,
        "coverage": coverage,
    }


def record_retrieval(root, day, symbol, marker, original, client_factory):
    destination = archive_path(root, RETRIEVAL_ARCHIVE / day / symbol / original["marker_sha256"])
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    request = bar_parameters(symbol, "sip", day, day)
    with (destination / "retrieval.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        store = SnapshotReuse(destination, resume=True)
        key = store.key("bars", request, ROLES)
        candidate = store.index.get(key)
        if candidate is None:
            candidate = store.get(client_factory(), "bars", request, roles=ROLES)
        if _check(candidate, collection=True) != candidate or candidate.parent != destination:
            raise ValueError("Candidate snapshot is outside its retrieval directory")
        manifest, coverage = grid(candidate, request, day)
        if sha256(marker) != original["marker_sha256"]:
            raise ValueError("Registered snapshot marker changed during review")
        receipt = {
            "status": "still_partial" if coverage["missing"] else "complete_grid_for_review",
            "session_date_et": day,
            "symbol": symbol,
            "original": original,
            "retrieval": {
                "snapshot": str(candidate.relative_to(root)),
                "snapshot_checksum": manifest["checksum"],
                "retrieved_at_utc": manifest["retrieval_time_utc"],
                "coverage": coverage,
            },
        }
        path = destination / "review.json"
        publish(path, receipt)
    print(f"{day} {symbol}: {receipt['status']} ({coverage['present']}/{coverage['expected']})")
    print(f"Review evidence: {path}")
    return receipt


def run(root, now, client_factory):
    original = archive_path(root, ORIGINAL_ARCHIVE)
    sessions = schedule("2026-11-30", "2027-06-01")
    due = sessions[sessions.close <= now - timedelta(minutes=20)]
    reviewed, failures = 0, 0
    for day in due.index.strftime("%Y-%m-%d"):
        for symbol in SYMBOLS:
            try:
                gap = inspect_original(root, original, day, symbol)
                if gap is None:
                    continue
                marker, record = gap
                receipt = record_retrieval(root, day, symbol, marker, record, client_factory)
                reviewed += 1
                failures += int(receipt["status"] == "still_partial")
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                FetchError,
                MissingCredentials,
            ) as error:
                print(f"{day} {symbol}: gap retrieval blocked by {error}")
                failures += 1
    print(f"Reviewed {reviewed} partial snapshots; {failures} incomplete or unverifiable")
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Private archive root does not exist")
        return run(
            root, datetime.now(UTC), lambda: HistoricalClient(Credentials.from_environment())
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
