"""Compare frozen SIP replay bars with a separately retained historical retrieval."""

import argparse
import json
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pandas as pd
from audit_approved_replay_clock import SPLITS, context_snapshot
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient, Page
from tradingbuddy.data.approved_replay import check_historical_bar_clock
from tradingbuddy.data.collect import SnapshotReuse, bar_parameters
from tradingbuddy.data.snapshots import normalize, verify_snapshot
from tradingbuddy.data.validate import validate_bars
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-sip-recheck-v1")
ROLES = ["approved_sip_same_feed_recheck"]
FIELDS = ["open", "high", "low", "close", "volume"]


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("SIP recheck evidence path contains a symlink")
    return path


def page_bytes(path, relative, checksums):
    raw = checked(path / relative).read_bytes()
    if sha256(raw).hexdigest() != checksums[relative]:
        raise ValueError(f"Changed SIP recheck page: {relative}")
    return raw


def receive_time(value):
    return utc(datetime.fromisoformat(value))


def replay_snapshot(path, request, *, roles=ROLES):
    """Rebuild the exact range from the retained raw pages and verify the normalized copy."""
    manifest_raw = checked(path / "manifest.json").read_bytes()
    manifest = json.loads(manifest_raw)
    symbol = request["symbols"]
    adjustment = request["adjustment"]
    if (
        manifest["request_parameters"] != request
        or (manifest["kind"], manifest["symbol"], manifest["feed"], manifest["adjustment"])
        != ("bars", symbol, "sip", adjustment)
        or manifest["roles"] != roles
        or not manifest["pages"]
    ):
        raise ValueError("SIP recheck archive disagrees with the approved range request")
    if verify_snapshot(checked(path)) != manifest:
        raise ValueError("SIP recheck manifest changed during verification")

    pages, checksums = manifest["pages"], manifest["checksums"]
    frames, clocks, tokens = [], [], set()
    page_request = request
    previous = receive_time(manifest["retrieval_time_utc"])
    for index, page in enumerate(pages):
        raw_name = f"raw/{index:06}.json"
        normalized_name = f"normalized/{index:06}.parquet"
        retrieved = receive_time(page["retrieval_time_utc"])
        if (
            page["raw_file"] != raw_name
            or page["request_parameters"] != page_request
            or retrieved < previous
        ):
            raise ValueError("SIP recheck page request or retrieval order disagrees")
        raw = page_bytes(path, raw_name, checksums)
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("SIP recheck page must contain a response object")
        token = payload.get("next_page_token")
        if (index == len(pages) - 1) != (token in (None, "")) or (
            token not in (None, "") and (not isinstance(token, str) or token in tokens)
        ):
            raise ValueError("SIP recheck pagination is incomplete or repeated")
        vendor_page = Page(raw, payload, page_request, page["retrieval_time_utc"])
        frame = normalize(vendor_page, "bars", symbol, "sip", adjustment)
        retained = pd.read_parquet(BytesIO(page_bytes(path, normalized_name, checksums)))
        if len(frame) != page["record_count"] or not frame.equals(retained):
            raise ValueError("SIP recheck normalized page disagrees with its original response")
        frames.append(frame)
        clocks.append(retrieved.isoformat())
        previous = retrieved
        if token:
            tokens.add(token)
            page_request = {**request, "page_token": token}

    data = pd.concat(frames, ignore_index=True)
    start, end = (pd.Timestamp(request[field]) for field in ("start", "end"))
    if (
        len(data) != manifest["record_count"]
        or int(data.regular_session.sum()) != manifest["regular_session_record_count"]
        or not data.event_time.between(start, end).all()
    ):
        raise ValueError("SIP recheck bar counts or requested range disagree")
    return data, {
        "request": request,
        "snapshot": path.name,
        "manifest_sha256": sha256(manifest_raw).hexdigest(),
        "snapshot_checksum": manifest["checksum"],
        "page_count": len(pages),
        "first_page_received_at_utc": clocks[0],
        "last_page_received_at_utc": clocks[-1],
    }


def compare_bars(approved, recheck, start, end):
    regular = recheck.loc[recheck.regular_session]
    check_historical_bar_clock(regular)
    frozen_quality = validate_bars(approved, start, end)
    recheck_quality = validate_bars(regular, start, end)
    if not frozen_quality["decision_data_ready"] or not recheck_quality["quality_pass"]:
        raise ValueError("SIP recheck needs complete approved data and unambiguous new bars")

    original = approved.set_index("event_time")[FIELDS]
    retrieved = regular.set_index("event_time")[FIELDS]
    paired = original.index.intersection(retrieved.index)
    changed_fields = original.loc[paired].ne(retrieved.loc[paired])
    changed = changed_fields.any(axis=1)
    session_dates = paired[changed].tz_convert("America/New_York").date
    return {
        "calendar_minutes": frozen_quality["expected_minutes"],
        "approved_regular_bars": len(original),
        "recheck_regular_bars": len(retrieved),
        "recheck_non_regular_bars": len(recheck) - len(regular),
        "missing_regular_minutes_in_recheck": recheck_quality["missing_minutes"],
        "recheck_zero_volume_minutes": recheck_quality["zero_volume"],
        "paired_minutes": len(paired),
        "identical_ohlcv_minutes": len(paired) - int(changed.sum()),
        "changed_ohlcv_minutes": int(changed.sum()),
        "changed_ohlcv_sessions": len(set(session_dates)),
        "changed_minutes_by_field": {name: int(changed_fields[name].sum()) for name in FIELDS},
    }


def audit_split(repo, archive, split, client):
    inputs = load_approved_replay_inputs(split, config_dir=repo / "configs", data_dir=repo / "data")
    start, end = str(inputs.start), str(inputs.end)
    bounds = {"start": start, "end": end}
    spy, _, spy_proof = context_snapshot(repo / "data", split, bounds)
    approved = {
        "XLF": (
            inputs.frame,
            {"snapshot_manifest_sha256": inputs.approval["snapshot_manifests"][split]},
        ),
        "SPY": (spy, spy_proof),
    }
    folder = checked(archive / split)
    if client is not None:
        folder.mkdir(parents=True, exist_ok=True)
    store = SnapshotReuse(folder, resume=True)
    result = {}
    for symbol, (frame, proof) in approved.items():
        request = bar_parameters(symbol, "sip", start, end)
        path = store.index.get(store.key("bars", request, ROLES))
        if path is None:
            if client is None:
                raise FileNotFoundError(f"Missing SIP recheck for {split} {symbol}; use --fetch")
            path = store.get(client, "bars", request, roles=ROLES)
        recheck, source = replay_snapshot(checked(path), request)
        result[symbol] = {
            "approved_source": proof,
            "recheck_source": source,
            **compare_bars(frame, recheck, start, end),
        }
    return {"approved_dates": bounds, "symbols": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect absent exact-range snapshots")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        archive = checked(root / ARCHIVE)
        repo = Path(__file__).resolve().parents[1]
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        result = {
            "scope": "approved_sip_bars_vs_later_same_feed_retrieval",
            "original_market_receipt_times": "unobserved",
            "splits": {split: audit_split(repo, archive, split, client) for split in SPLITS},
        }
        publish(checked(archive / "both.json"), result)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
