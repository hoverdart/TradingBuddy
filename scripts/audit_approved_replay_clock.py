"""Verify approved historical replay visibility without running the strategy evaluator."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

from buddycore.clock import ReplayClock
from tradingbuddy.data.access import _check
from tradingbuddy.data.approved_replay import HISTORICAL_BAR_AVAILABILITY, load_approved_bars
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.replay import _session_bars
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-replay-clock-v1")
SPLITS = ("exploration", "validation")
BEFORE = timedelta(microseconds=1)
GRID_FIELDS = ["session_date", "event_time", "bar_end", "available_at"]


def check_session(observations, opening, closing):
    count = (closing - opening) // MINUTE
    if len(observations) != count:
        raise ValueError("Unexpected approved session size")
    clock = ReplayClock(observations)
    if clock.visible_bars(opening):
        raise ValueError("A minute bar is already visible at the open")
    for index, observation in enumerate(observations, start=1):
        cutoff = opening + index * MINUTE
        visible = clock.visible_bars(cutoff)
        if len(visible) != index or visible[-1] is not observation:
            raise ValueError(f"Wrong replay clock prefix at {cutoff.isoformat()}")

    checkpoints = sorted(index for index in {1, 5, 30, 60, count} if 1 <= index <= count)
    for index in checkpoints:
        cutoff = opening + index * MINUTE
        for as_of, expected_count in ((cutoff - BEFORE, index - 1), (cutoff, index)):
            minutes = visible_minutes(observations, session_open=opening, as_of=as_of)
            expected = {opening + offset * MINUTE for offset in range(expected_count)}
            if set(minutes) != expected:
                raise ValueError(f"Wrong feature-input prefix at {as_of.isoformat()}")
            if index >= 5 and index % 5 == 0:
                candle_inputs = complete_minutes(minutes, cutoff - 5 * MINUTE, 5)
                if (candle_inputs is not None) != (as_of == cutoff):
                    raise ValueError(f"Wrong five-minute input availability at {as_of.isoformat()}")
    return count + 1, 2 * len(checkpoints)


def audit_series(frame, manifest, calendar, *, symbol):
    if len(frame) != manifest["record_count"]:
        raise ValueError("Approved bars disagree with their manifest record count")
    durations, utc_openings = Counter(), Counter()
    clock_cutoffs, feature_cutoffs = 0, 0
    # The session constructor retains the normal replay quality checks and schemas.
    for day, data in frame.groupby("session_date", sort=True):
        session = calendar.loc[day]
        opening, closing = session.open.to_pydatetime(), session.close.to_pydatetime()
        observations = _session_bars(data, symbol=symbol, feed="sip", session_date=day)
        clock_count, feature_count = check_session(observations, opening, closing)
        durations[len(observations)] += 1
        utc_openings[opening.strftime("%H:%M")] += 1
        clock_cutoffs += clock_count
        feature_cutoffs += feature_count
    return {
        "normalized_snapshot_checksum": manifest["checksum"],
        "sessions": sum(durations.values()),
        "session_minutes_counts": dict(durations),
        "session_openings_utc_counts": dict(utc_openings),
        "bars": len(frame),
        "clock_cutoffs_checked": clock_cutoffs,
        "feature_boundary_cutoffs_checked": feature_cutoffs,
    }


def context_snapshot(data_dir, split, bounds):
    """Use the locally prepared SPY context for exactly the frozen XLF dates."""
    if split not in SPLITS:
        raise ValueError("SPY context requires exploration or validation")
    root = _check(data_dir / "approved")
    split_root = root / split
    snapshot = split_root / "SPY-sip-raw"
    manifest_path = snapshot / "manifest.json"
    preparation_path = root / "dataset-preparation-v1.json"
    if _check(manifest_path) != manifest_path or _check(preparation_path) != preparation_path:
        raise ValueError("SPY context files must reside in the approved dataset layout")

    preparation_raw, manifest_raw = preparation_path.read_bytes(), manifest_path.read_bytes()
    preparation = json.loads(preparation_raw)["symbols"]["SPY"][split]
    manifest = json.loads(manifest_raw)
    if (
        manifest.get("split") != split
        or manifest.get("date_bounds") != bounds
        or manifest.get("record_count") != preparation["rows"]
        or manifest.get("checksums") != {"normalized/000000.parquet": preparation["checksum"]}
        or Path(manifest["source_snapshot"]).name != preparation["source_snapshot"]
    ):
        raise ValueError("SPY context manifest does not match the prepared split")
    manifest_digest = sha256(manifest_raw).hexdigest()
    frame, verified = load_approved_bars(
        snapshot, symbol="SPY", feed="sip", manifest_sha256=manifest_digest
    )
    if verified != manifest:
        raise ValueError("SPY context manifest changed while loading")
    return (
        frame,
        manifest,
        {
            "snapshot_manifest_sha256": manifest_digest,
            "dataset_preparation_sha256": sha256(preparation_raw).hexdigest(),
            "normalized_page_sha256": preparation["checksum"],
        },
    )


def check_context_grid(xlf, spy):
    if not xlf[GRID_FIELDS].reset_index(drop=True).equals(spy[GRID_FIELDS].reset_index(drop=True)):
        raise ValueError("SPY and XLF have different minute or availability grids")
    return len(spy)


def audit_split(split, *, config_dir=Path("configs"), data_dir=Path("data"), include_spy=False):
    inputs = load_approved_replay_inputs(split, config_dir=config_dir, data_dir=data_dir)
    bounds = {"start": str(inputs.start), "end": str(inputs.end)}
    calendar = schedule(bounds["start"], bounds["end"])
    result = {
        "approved_dates": bounds,
        "snapshot_manifest_sha256": inputs.approval["snapshot_manifests"][split],
        **audit_series(inputs.frame, inputs.manifest, calendar, symbol="XLF"),
    }
    if include_spy:
        frame, manifest, evidence = context_snapshot(data_dir, split, bounds)
        result["spy_context"] = {
            **evidence,
            "paired_minutes": check_context_grid(inputs.frame, frame),
            **audit_series(frame, manifest, calendar, symbol="SPY"),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=(*SPLITS, "both"), nargs="?", default="both")
    parser.add_argument("--include-spy-context", action="store_true")
    args = parser.parse_args()
    try:
        selected = SPLITS if args.split == "both" else (args.split,)
        root = _check(ARCHIVE, collection=True)
        suffix = "-with-spy-context" if args.include_spy_context else ""
        destination = _check(root / f"{args.split}{suffix}.json", collection=True)
        if destination.parent != root:
            raise ValueError("Visibility receipt must reside in its quarantine directory")
        report = {
            "scope": "approved_historical_visibility",
            "availability_basis": HISTORICAL_BAR_AVAILABILITY,
            "receipt_latency": "unknown",
            "splits": {
                split: audit_split(split, include_spy=args.include_spy_context)
                for split in selected
            },
        }
        publish(destination, report)
        print(json.dumps(report, indent=2))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
