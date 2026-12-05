"""Compare IEX and SIP minute coverage on the frozen exploration and validation dates."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd
from audit_approved_replay_clock import SPLITS, check_context_grid, context_snapshot
from check_forward_coverage import DEFAULT_ROOT

from tradingbuddy.data.access import _check, load_collection
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.approved_replay import check_historical_bar_clock
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import SnapshotReuse, bar_parameters
from tradingbuddy.data.snapshots import sha256, verify_snapshot
from tradingbuddy.data.validate import validate_bars
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-feed-coverage-v1")
VALIDATION_ARCHIVE = Path("data/quarantine/iex-huber-quote-validation-v1")
VALIDATION_COVERAGE_SHA256 = "69d0fa69888fb3ad38da2dd51fa28600b54b7d1d262f4d6b96ae95363aad97ad"
SYMBOLS = ("XLF", "SPY")
READINESS_WINDOWS = ("first_30", "first_35", "closing_minute", "complete_session")
REFERENCE_CUTOFFS = range(31, 36)
ROLES = ["approved_exploration_feed_coverage"]


def validation_snapshot(repo, symbol):
    source = _check(repo / VALIDATION_ARCHIVE / "coverage.json", collection=True)
    if source.parent != repo / VALIDATION_ARCHIVE or sha256(source) != VALIDATION_COVERAGE_SHA256:
        raise ValueError("Archived IEX validation coverage receipt disagrees")
    evidence = json.loads(source.read_bytes())["bars"][symbol]
    folder = _check(repo / evidence["snapshot"], collection=True)
    if folder.parent != source.parent:
        raise ValueError("Expected IEX validation bars in the original archive")
    return folder, evidence["checksum"]


def read_iex(path, request, *, bound_checksum=None):
    manifest_file = path / "manifest.json"
    if _check(manifest_file, collection=True) != manifest_file:
        raise ValueError("IEX snapshot manifest must be at the archive root")
    manifest_digest = sha256(manifest_file)
    manifest = verify_snapshot(path)
    if (
        manifest["request_parameters"] != request
        or (manifest["kind"], manifest["feed"], manifest["symbol"], manifest["adjustment"])
        != ("bars", "iex", request["symbols"], "raw")
        or (bound_checksum is not None and manifest["checksum"] != bound_checksum)
    ):
        raise ValueError("IEX bars disagree with the exact scoped request")
    frame = load_collection(path / "normalized")
    left, right = (pd.Timestamp(request[key]) for key in ("start", "end"))
    if (
        sha256(manifest_file) != manifest_digest
        or len(frame) != manifest["record_count"]
        or frame.empty
        or not frame.symbol.eq(request["symbols"]).all()
        or not frame.feed.eq("iex").all()
        or not frame.adjustment.eq("raw").all()
        or not frame.event_time.between(left, right).all()
    ):
        raise ValueError("IEX bar snapshot contents disagree with the scoped manifest")
    return frame, {
        "manifest_sha256": manifest_digest,
        "snapshot_checksum": manifest["checksum"],
        "provider_retrieval_at_utc": manifest["retrieval_time_utc"],
    }


def opening_reference_windows(expected, missing, *, opening_range_complete):
    windows, contiguous = {}, 0
    for offset, minute in enumerate(expected[: REFERENCE_CUTOFFS.stop - 1], start=1):
        contiguous = 0 if minute in missing else contiguous + 1
        if offset in REFERENCE_CUTOFFS:
            windows[str(offset)] = {
                "cutoff_utc": (minute + pd.Timedelta(minutes=1)).isoformat(),
                "opening_range_and_test_pair_complete": opening_range_complete and contiguous >= 2,
                "max_complete_trailing_lookback_minutes": max(0, contiguous - 2),
            }
    return windows


def day_coverage(expected, available, *, opening_references=False):
    missing = expected.difference(available)
    result = {
        "expected_minutes": len(expected),
        "missing_usable_minutes": len(missing),
        "first_30": len(expected) >= 30 and not expected[:30].intersection(missing).size,
        "first_35": len(expected) >= 35 and not expected[:35].intersection(missing).size,
        "closing_minute": bool(expected[-1] not in missing),
        "complete_session": len(missing) == 0,
    }
    if opening_references:
        result["opening_reference_windows"] = opening_reference_windows(
            expected, missing, opening_range_complete=result["first_30"]
        )
    return result


def summarize(days):
    return {
        "regular_session_minutes": sum(row["expected_minutes"] for row in days.values()),
        "missing_usable_minutes": sum(row["missing_usable_minutes"] for row in days.values()),
        "complete_sessions_by_window": {
            window: sum(row[window] for row in days.values()) for window in READINESS_WINDOWS
        },
    }


def summarize_opening_references(days):
    by_offset = defaultdict(list)
    for day in days.values():
        for offset, window in day["opening_reference_windows"].items():
            by_offset[offset].append(window)

    summary = {}
    for offset, windows in by_offset.items():
        trailing, common = Counter(), Counter()
        for window in windows:
            capacity = window["max_complete_trailing_lookback_minutes"]
            trailing[capacity] += 1
            if window["opening_range_and_test_pair_complete"]:
                common[capacity] += 1
        summary[offset] = {
            "sessions": len(windows),
            "opening_range_and_test_pair_complete_sessions": sum(common.values()),
            "sessions_by_trailing_lookback_capacity": dict(sorted(trailing.items())),
            "opening_range_and_pair_sessions_by_trailing_lookback_capacity": dict(
                sorted(common.items())
            ),
        }
    return summary


def compare_coverage(calendar, series, start, end, *, opening_references=False):
    reports = {}
    for feed, frames in series.items():
        usable = {}
        for symbol, frame in frames.items():
            regular = frame.loc[frame.regular_session]
            check_historical_bar_clock(regular)
            if not validate_bars(regular, start, end)["quality_pass"]:
                raise ValueError(f"Unusable regular-session bar data for {symbol} {feed}")
            usable[symbol] = pd.DatetimeIndex(regular.loc[regular.volume.gt(0), "event_time"])
        by_series = {**usable, "paired": usable["XLF"].intersection(usable["SPY"])}
        reports[feed] = {tag: {"sessions": {}} for tag in by_series}
        for session, row in calendar.iterrows():
            day = session.date().isoformat()
            expected = pd.date_range(row.open, row.close, freq="min", inclusive="left")
            for tag, available in by_series.items():
                reports[feed][tag]["sessions"][day] = day_coverage(
                    expected, available, opening_references=opening_references
                )
        for value in reports[feed].values():
            value.update(summarize(value["sessions"]))
            if opening_references:
                value["opening_reference_summary"] = summarize_opening_references(value["sessions"])
    return reports


def scoped_iex_frames(repo, archive, split, start, end, *, fetch=False):
    frames, evidence = {}, {}
    if split == "exploration":
        folder = _check(archive / split, collection=True)
        if folder.parent != archive:
            raise ValueError("IEX exploration archive must be directly inside the coverage archive")
        store = SnapshotReuse(folder, resume=True)
    for symbol in SYMBOLS:
        request = bar_parameters(symbol, "iex", start, end)
        if split == "validation":
            path, checksum = validation_snapshot(repo, symbol)
        else:
            path = store.index.get(store.key("bars", request, ROLES))
            checksum = None
            if path is None:
                if not fetch:
                    raise ValueError(f"IEX exploration archive for {symbol} is missing")
                folder.mkdir(parents=True, exist_ok=True)
                client = HistoricalClient(Credentials.from_environment())
                path = store.get(client, "bars", request, roles=ROLES)
        frames[symbol], evidence[symbol] = read_iex(path, request, bound_checksum=checksum)
    return frames, evidence


def audit_split(repo, archive, split, *, fetch=False, opening_references=False):
    approved = load_approved_replay_inputs(
        split, config_dir=repo / "configs", data_dir=repo / "data"
    )
    start, end = str(approved.start), str(approved.end)
    bounds = {"start": start, "end": end}
    spy, _, spy_evidence = context_snapshot(repo / "data", split, bounds)
    matched = check_context_grid(approved.frame, spy)
    frames, iex_evidence = scoped_iex_frames(repo, archive, split, start, end, fetch=fetch)
    sources = {"sip": {"XLF": approved.frame, "SPY": spy}, "iex": frames}
    evidence = {
        "sip": {
            "XLF": {"manifest_sha256": approved.approval["snapshot_manifests"][split]},
            "SPY": spy_evidence,
        },
        "iex": iex_evidence,
    }
    calendar = schedule(start, end)
    return {
        "approved_dates": bounds,
        "paired_sip_minutes": matched,
        "session_count": len(calendar),
        "sources": evidence,
        "coverage": compare_coverage(
            calendar, sources, start, end, opening_references=opening_references
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=(*SPLITS, "both"), nargs="?", default="both")
    parser.add_argument("--fetch", action="store_true", help="Collect absent IEX exploration bars")
    parser.add_argument(
        "--opening-reference-windows", action="store_true", help="Check common H1 and C5 inputs"
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = _check(root / ARCHIVE, collection=True)
        if not root.is_dir() or archive != root / ARCHIVE:
            raise ValueError("Use an existing private coverage root without archive symlinks")
        select = SPLITS if args.split == "both" else (args.split,)
        repo = Path(__file__).resolve().parents[1]
        result = {
            "scope": (
                "approved_dates_historical_opening_reference_coverage"
                if args.opening_reference_windows
                else "approved_dates_historical_minute_coverage"
            ),
            "original_provider_receipt_times": "unobserved",
            "splits": {
                split: audit_split(
                    repo,
                    archive,
                    split,
                    fetch=args.fetch,
                    opening_references=args.opening_reference_windows,
                )
                for split in select
            },
        }
        if args.opening_reference_windows:
            result["availability_basis"] = "historical_bar_end_assumption"
        suffix = "-opening-references" if args.opening_reference_windows else ""
        receipt = _check(archive / f"{args.split}{suffix}.json", collection=True)
        publish(receipt, result)
    except (OSError, RuntimeError, TypeError, KeyError, ValueError) as error:
        parser.error(str(error))
    for split, entry in result["splits"].items():
        for feed, rows in entry["coverage"].items():
            key = (
                "opening_reference_summary"
                if args.opening_reference_windows
                else "complete_sessions_by_window"
            )
            print(split, feed, json.dumps({label: values[key] for label, values in rows.items()}))


if __name__ == "__main__":
    main()
