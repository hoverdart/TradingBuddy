"""Trace approved replay bars to their original collection page receipts."""

import argparse
import json
import re
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_approved_replay_clock import SPLITS, context_snapshot
from audit_approved_sip_recheck import FIELDS, checked, page_bytes
from check_forward_coverage import DEFAULT_ROOT

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.snapshots import normalize
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-bar-lineage-v1")
ROW_FIELDS = [
    "event_time",
    "bar_start",
    "bar_end",
    "available_at",
    "availability_basis",
    "session_date",
    "vendor_response_hash",
    *FIELDS,
]


def parent_path(data_dir, symbol, snapshot):
    if re.fullmatch(rf"bars-{re.escape(symbol)}-[0-9a-f]{{32}}", snapshot) is None:
        raise ValueError("Invalid original SIP snapshot identifier")
    root = checked(data_dir / "quarantine")
    matches = [checked(folder) for folder in root.glob(f"collection-*/{snapshot}")]
    if len(matches) != 1:
        raise ValueError("Expected one original collection snapshot for the approved bars")
    return matches[0]


def read_manifest(path, symbol, expected_checksum):
    raw = checked(path / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    request = manifest["request_parameters"]
    digest = sha256(json.dumps(manifest["checksums"], sort_keys=True).encode()).hexdigest()
    if (
        manifest["snapshot_id"] != path.name
        or manifest["status"] != "complete"
        or manifest["vendor"] != "alpaca"
        or (manifest["kind"], manifest["symbol"], manifest["feed"], manifest["adjustment"])
        != ("bars", symbol, "sip", "raw")
        or (
            request["symbols"],
            request["feed"],
            request["adjustment"],
            request["timeframe"],
            request["sort"],
        )
        != (symbol, "sip", "raw", "1Min", "asc")
        or manifest["checksum"] != digest
        or digest != expected_checksum
    ):
        raise ValueError("Original SIP manifest differs from the approved source")
    return manifest, sha256(raw).hexdigest()


def approved_pages(frame, manifest):
    groups = dict(tuple(frame.groupby("vendor_response_hash", sort=False)))
    declared, matched = {}, {}
    request = manifest["request_parameters"]
    previously_retrieved = pd.Timestamp(manifest["retrieval_time_utc"])
    tokens = set()
    for index, page in enumerate(manifest["pages"]):
        raw_file = f"raw/{index:06}.json"
        received = pd.Timestamp(page["retrieval_time_utc"])
        if index:
            token = page["request_parameters"].get("page_token")
            if not isinstance(token, str) or not token or token in tokens:
                raise ValueError("Original SIP manifest has an invalid continuation token")
            tokens.add(token)
            expected_request = {**request, "page_token": token}
        else:
            expected_request = request
        if (
            page["raw_file"] != raw_file
            or page["request_parameters"] != expected_request
            or received.tz is None
            or received < previously_retrieved
        ):
            raise ValueError("Original SIP manifest has a mismatched page or retrieval clock")
        digest = manifest["checksums"][raw_file]
        if digest in declared:
            raise ValueError("Original SIP manifest reuses a response digest")
        declared[digest] = index
        previously_retrieved = received
        if digest in groups:
            rows = groups[digest]
            saved = pd.to_datetime(rows.retrieval_time, format="ISO8601", utc=True)
            if (
                len(rows) > page["record_count"]
                or not saved.eq(received).all()
                or not rows.bar_end.le(received).all()
            ):
                raise ValueError("Approved bars disagree with their original page receipt clock")
            matched[index] = rows
            if len(matched) == len(groups):
                break

    if sum(map(len, matched.values())) != len(frame) or not matched:
        raise ValueError("Approved bars refer to an unregistered original response digest")
    page_order = frame.sort_values("event_time").vendor_response_hash.map(declared)
    if not page_order.is_monotonic_increasing:
        raise ValueError("Approved bars disagree with original SIP page order")
    return matched


def verify_original_pages(path, manifest, frame, matched, start, end):
    """Use a later approved row to bound the entire earlier ascending response prefix."""
    first_requested = pd.Timestamp(manifest["request_parameters"]["start"])
    last_page = max(matched)
    upper_bound = matched[last_page].event_time.min()
    if not start <= first_requested <= upper_bound < end:
        raise ValueError("Approved rows do not bound the original SIP response prefix")

    pages = manifest["pages"]
    dates = set(frame.session_date)
    prior = first_requested
    for index in range(last_page):
        page = pages[index]
        name = page["raw_file"]
        raw = page_bytes(path, name, manifest["checksums"])
        payload = json.loads(raw)
        next_token = pages[index + 1]["request_parameters"]["page_token"]
        if not isinstance(payload, dict) or payload.get("next_page_token") != next_token:
            raise ValueError("Original SIP response disagrees with its recorded pagination")
        vendor = Page(raw, payload, page["request_parameters"], page["retrieval_time_utc"])
        rebuilt = normalize(vendor, "bars", manifest["symbol"], "sip", "raw")
        if (
            len(rebuilt) != page["record_count"]
            or rebuilt.empty
            or not rebuilt.event_time.is_unique
            or not rebuilt.event_time.is_monotonic_increasing
            or not rebuilt.event_time.between(prior, upper_bound, inclusive="left").all()
        ):
            raise ValueError("Original SIP response disagrees with the bounded prefix")
        prior = rebuilt.event_time.iloc[-1] + pd.Timedelta(nanoseconds=1)
        subset = rebuilt.loc[rebuilt.regular_session & rebuilt.session_date.isin(dates), ROW_FIELDS]
        expected = matched.get(index, frame.iloc[:0])[ROW_FIELDS]
        try:
            pd.testing.assert_frame_equal(
                subset.reset_index(drop=True),
                expected.reset_index(drop=True),
                check_dtype=False,
                check_exact=True,
            )
        except AssertionError:
            raise ValueError(f"Approved bars differ from original SIP page {index}") from None

    return {
        "approved_bars_linked_to_page_receipts": len(frame),
        "original_pages_rebuilt": last_page,
        "approved_bars_rebuilt_from_original_pages": len(frame) - len(matched[last_page]),
        "boundary_page": pages[last_page]["raw_file"],
        "boundary_page_approved_bars": len(matched[last_page]),
        "first_approved_event_on_boundary_page_utc": upper_bound.isoformat(),
    }


def audit(repo):
    data_dir = repo / "data"
    copies = {}
    bounds = {}
    for split in SPLITS:
        approved = load_approved_replay_inputs(
            split, config_dir=repo / "configs", data_dir=data_dir
        )
        bounds[split] = (approved.start, approved.end)
        spy, spy_manifest, _ = context_snapshot(
            data_dir, split, {"start": str(approved.start), "end": str(approved.end)}
        )
        for symbol, frame, manifest in (
            ("XLF", approved.frame, approved.manifest),
            ("SPY", spy, spy_manifest),
        ):
            key = (symbol, manifest["source_snapshot"], manifest["source_checksum"])
            copies.setdefault(key, []).append(frame)
    start, exploration_end = bounds["exploration"]
    validation_start, end = bounds["validation"]
    if exploration_end + timedelta(days=1) != validation_start:
        raise ValueError("Contiguous approved dates are required to bound the source prefix")
    left = pd.Timestamp(start, tz="America/New_York").tz_convert("UTC")
    right = pd.Timestamp(end + timedelta(days=1), tz="America/New_York").tz_convert("UTC")
    results = {}
    for (symbol, snapshot, checksum), frames in copies.items():
        root = parent_path(data_dir, symbol, snapshot)
        manifest, digest = read_manifest(root, symbol, checksum)
        frame = pd.concat(frames, ignore_index=True)
        matched = approved_pages(frame, manifest)
        results[snapshot] = {
            "symbol": symbol,
            "original_manifest_sha256": digest,
            "original_snapshot_checksum": checksum,
            **verify_original_pages(root, manifest, frame, matched, left, right),
        }
    return {
        "scope": "approved_bar_lineage_and_bounded_original_page_rebuild",
        "approved_start_et": str(start),
        "approved_end_et": str(end),
        "snapshots": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        repo = Path(__file__).resolve().parents[1]
        report = audit(repo)
        publish(checked(root / ARCHIVE / "original-page-receipts.json"), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
