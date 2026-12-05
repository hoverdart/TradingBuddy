"""Audit paired EIA and non-release market inputs at matching receipt offsets."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

import observe_eia_crude_inventory as publisher
import observe_eia_release_quotes as market
import pandas as pd
from opening_receipt_publication import checked, now_utc

from tradingbuddy.data.access import _check

UNREADABLE = (OSError, KeyError, TypeError, ValueError)


def publisher_evidence(root, release_day, release_slot, audit_clock):
    mark = pd.Timestamp(release_slot["mark_utc"])
    end = pd.Timestamp(release_slot["end_utc"])
    if audit_clock < mark:
        return {"status": "pending"}
    folder = root / publisher.ARCHIVE / "scheduled" / str(release_day)
    try:
        window = publisher.replay(folder, release_day, min(audit_clock, end))
    except UNREADABLE as error:
        return {"status": "invalid_archive", "reason": str(error)}
    first = window["first_verified"]
    report = {"attempts_within_window": dict(Counter(row["status"] for row in window["attempts"]))}
    if first is not None:
        cutoff = pd.Timestamp(first["available_at_utc"])
        if not mark <= cutoff <= end:
            return {
                **report,
                "status": "invalid_archive",
                "reason": "Publisher clock outside window",
            }
        return {**report, "status": "observed_in_window", "receipt": first}
    if audit_clock < end:
        return {**report, "status": "pending"}
    try:
        later = publisher.replay(folder, release_day, audit_clock)["first_verified"]
    except UNREADABLE as error:
        return {**report, "status": "invalid_archive", "reason": str(error)}
    if later is not None:
        return {**report, "status": "observed_after_window", "receipt": later}
    return {**report, "status": "unobserved_in_window"}


def market_evidence(root, slot, audit_clock):
    end = pd.Timestamp(slot["end_utc"])
    if audit_clock < end + market.BAR_GRACE:
        return {"status": "pending"}, None
    attempt = root / market.ARCHIVE / slot["session_date_et"]
    try:
        if (
            audit_clock < market.planned_capture_end(slot) + market.BAR_GRACE
            and not checked(attempt / "manifest.json").exists()
        ):
            return {"status": "pending"}, None
        report, evidence = market.verify(attempt, slot, captured_by=audit_clock)
    except UNREADABLE as error:
        return {"status": "invalid_archive", "reason": str(error)}, None
    result = {
        key: report[key]
        for key in ("status", "manifest_sha256", "raw_frames_sha256", "capture_channels")
        if key in report
    }
    if result["status"] == "capture_pending":
        result["status"] = "pending"
    if evidence is not None and evidence[1] is None:
        result["status"] = "quote_only_archive"
        evidence = None
    return result, evidence


def paired_checkpoint(captures, slots, release_cutoff):
    offset = release_cutoff - pd.Timestamp(slots["release"]["mark_utc"])
    observations = {}
    gaps = []
    for role, slot in slots.items():
        mark, start, end = (pd.Timestamp(slot[f"{key}_utc"]) for key in ("mark", "start", "end"))
        cutoff = mark + offset
        if not mark <= cutoff <= end:
            raise ValueError(f"Matched {role} cutoff falls outside its planned window")
        snapshot = market.market_checkpoint(captures[role], start, end, cutoff)
        observations[role] = snapshot
        for symbol, row in snapshot["quotes"].items():
            if row["status"] != "two_sided_quote":
                gaps.append(
                    {"role": role, "symbol": symbol, "input": "quote", "status": row["status"]}
                )
        for symbol, grid in snapshot["completed_bars"].items():
            for minute in grid["minutes"]:
                if minute["status"] != "available":
                    gaps.append(
                        {
                            "role": role,
                            "symbol": symbol,
                            "input": "bar",
                            "minute_start_utc": minute["minute_start_utc"],
                            "status": minute["status"],
                        }
                    )
    return {
        "status": "incomplete_observed_inputs" if gaps else "complete_observed_inputs",
        "receipt_offset_ns": offset.value,
        "observations": observations,
        "gaps": gaps,
    }


def audit(root, audit_clock, *, release_date=None):
    grouped = {}
    for slot in market.plan().values():
        day = date.fromisoformat(slot["reference_release_date_et"])
        grouped.setdefault(day, {})[slot["role"]] = slot
    if release_date is not None and release_date not in grouped:
        raise ValueError("Release date is outside the matched EIA pilot")

    pairs = []
    for day, slots in sorted(grouped.items()):
        if release_date is not None and day != release_date:
            continue
        eia = publisher_evidence(root, day, slots["release"], audit_clock)
        evidence, captures = {}, {}
        for role, slot in slots.items():
            evidence[role], captures[role] = market_evidence(root, slot, audit_clock)
        pair = {
            "release_date_et": day.isoformat(),
            "schedule": slots,
            "publisher": eia,
            "market_archives": evidence,
        }
        if eia["status"] == "pending" or any(
            row["status"] == "pending" for row in evidence.values()
        ):
            pair["status"] = "pending"
        elif eia["status"] != "observed_in_window" or any(
            item is None for item in captures.values()
        ):
            pair["status"] = "unmatched_evidence"
        else:
            pair.update(
                paired_checkpoint(captures, slots, pd.Timestamp(eia["receipt"]["available_at_utc"]))
            )
        pairs.append(pair)
    return {
        "scope": "eia_paired_receipt_input_coverage_v1",
        "feed": "iex",
        "audit_clock_utc": audit_clock.isoformat(),
        "clock": "reconstruction_from_archived_market_receipts",
        "pair_status_counts": dict(Counter(pair["status"] for pair in pairs)),
        "pairs": pairs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=market.DEFAULT_ROOT)
    parser.add_argument("--release-date", type=date.fromisoformat)
    args = parser.parse_args()
    try:
        root = checked(_check(args.root, collection=True))
        result = audit(root, now_utc(), release_date=args.release_date)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
