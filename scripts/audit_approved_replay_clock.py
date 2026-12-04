"""Verify approved historical replay visibility without running the strategy evaluator."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

import pandas as pd

from buddycore.clock import ReplayClock
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.replay import _session_bars
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.features import MINUTE, complete_minutes, visible_minutes
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-replay-clock-v1")
SPLITS = ("exploration", "validation")
AVAILABILITY_BASIS = "historical_bar_end_assumption"
BEFORE = timedelta(microseconds=1)


def check_timestamp_fields(frame):
    for name in ("event_time", "bar_start", "bar_end", "available_at"):
        values = frame[name]
        if (
            not isinstance(values.dtype, pd.DatetimeTZDtype)
            or str(values.dtype.tz) != "UTC"
            or values.hasnans
        ):
            raise ValueError(f"Approved replay {name} must contain timezone-aware UTC timestamps")
    if not frame.event_time.equals(frame.bar_start) or not frame.bar_end.equals(
        frame.bar_start + MINUTE
    ):
        raise ValueError("Approved replay bars must have aligned one-minute event and end times")
    if (
        not frame.available_at.equals(frame.bar_end)
        or set(frame.availability_basis) != {AVAILABILITY_BASIS}
        or frame.received_time.notna().any()
    ):
        raise ValueError(
            "Approved replay must preserve the historical bar-end availability assumption"
        )
    if not frame.regular_session.notna().all() or not frame.regular_session.eq(True).all():
        raise ValueError("Approved replay snapshot has rows outside the regular session")
    local_dates = frame.bar_start.dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d")
    if not frame.session_date.equals(local_dates):
        raise ValueError("Approved replay timestamp and New York session date disagree")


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
    check_timestamp_fields(inputs.frame)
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
            "availability_basis": AVAILABILITY_BASIS,
            "receipt_latency": "unknown",
            "splits": {split: audit_split(split) for split in selected},
        }
        publish(destination, report)
        print(json.dumps(report, indent=2))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
