"""Verify approved historical replay visibility without running the strategy evaluator."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from buddycore.clock import ReplayClock
from tradingbuddy.data.access import _check
from tradingbuddy.data.approved_replay import HISTORICAL_BAR_AVAILABILITY
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.replay import _session_bars
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-replay-clock-v1")
SPLITS = ("exploration", "validation")
BEFORE = timedelta(microseconds=1)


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


def audit_split(split, *, config_dir=Path("configs"), data_dir=Path("data")):
    inputs = load_approved_replay_inputs(split, config_dir=config_dir, data_dir=data_dir)
    if len(inputs.frame) != inputs.manifest["record_count"]:
        raise ValueError("Approved bars disagree with their manifest record count")
    calendar = schedule(str(inputs.start), str(inputs.end))
    durations, utc_openings = Counter(), Counter()
    clock_cutoffs, feature_cutoffs = 0, 0
    # The session constructor retains the normal replay quality checks and schemas.
    for day, data in inputs.frame.groupby("session_date", sort=True):
        session = calendar.loc[day]
        opening, closing = session.open.to_pydatetime(), session.close.to_pydatetime()
        observations = _session_bars(data, symbol="XLF", feed="sip", session_date=day)
        clock_count, feature_count = check_session(observations, opening, closing)
        durations[len(observations)] += 1
        utc_openings[opening.strftime("%H:%M")] += 1
        clock_cutoffs += clock_count
        feature_cutoffs += feature_count
    return {
        "approved_dates": {"start": str(inputs.start), "end": str(inputs.end)},
        "snapshot_manifest_sha256": inputs.approval["snapshot_manifests"][split],
        "normalized_snapshot_checksum": inputs.manifest["checksum"],
        "sessions": len(inputs.days),
        "session_minutes_counts": dict(durations),
        "session_openings_utc_counts": dict(utc_openings),
        "bars": len(inputs.frame),
        "clock_cutoffs_checked": clock_cutoffs,
        "feature_boundary_cutoffs_checked": feature_cutoffs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=(*SPLITS, "both"), nargs="?", default="both")
    args = parser.parse_args()
    try:
        selected = SPLITS if args.split == "both" else (args.split,)
        root = _check(ARCHIVE, collection=True)
        destination = _check(root / f"{args.split}.json", collection=True)
        if destination.parent != root:
            raise ValueError("Visibility receipt must reside in its quarantine directory")
        report = {
            "scope": "approved_historical_visibility",
            "availability_basis": HISTORICAL_BAR_AVAILABILITY,
            "receipt_latency": "unknown",
            "splits": {split: audit_split(split) for split in selected},
        }
        publish(destination, report)
        print(json.dumps(report, indent=2))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
