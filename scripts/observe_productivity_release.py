"""Capture the dated Department of Labor copy of the December BLS productivity release."""

import argparse
import json
import re
from pathlib import Path

import scheduled_publisher_receipts as receipts
from audit_productivity_vintages import (
    EDITIONS,
    INDEX,
    UNREADABLE,
    dated_pdf,
    index_pdf,
    parse_pdf,
    revision,
    schedule_clock,
)
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/bls-productivity-and-costs-v1")
QUARTER = "2026Q3"
PRELIMINARY, REVISED = EDITIONS[QUARTER]
RELEASE = schedule_clock(REVISED)
SLOTS = receipts.release_slots(RELEASE)


def sources(day):
    return {"publisher-index": INDEX, "dated-pdf": dated_pdf(day)}


def plan():
    return {
        "reference_quarter": QUARTER,
        "release_date_et": REVISED.isoformat(),
        "scheduled_at_utc": RELEASE.isoformat(),
        "sources": sources(REVISED),
        "slots": receipts.slot_plan(SLOTS),
    }


def capture(folder, started, day=REVISED):
    receipts.capture(folder, sources(day), started, request)


def reconstruct(folder, start=None, *, day=REVISED, kind="revised"):
    def verify(index, pdf):
        if index_pdf(index) != dated_pdf(day):
            raise ValueError("DOL index does not link the scheduled productivity edition")
        report, _ = parse_pdf(pdf, QUARTER, kind, day)
        return report

    return receipts.reconstruct(folder, sources(day), verify, UNREADABLE, start)


def baseline_path(archive):
    return checked(archive / "baselines" / f"{QUARTER}.json")


def load_baseline(archive, cutoff):
    published = read_timed_report(baseline_path(archive), cutoff)
    if published is None:
        return None
    raw, available = published
    stage = json.loads(raw)
    attempt = stage.pop("archive")
    if (
        re.fullmatch(r"tmp[a-z0-9_]+", attempt) is None
        or not schedule_clock(PRELIMINARY) <= available < RELEASE
        or stamp(stage["last_source_received_at_utc"]) > available
    ):
        raise ValueError("Preliminary productivity archive or publication clock is invalid")
    folder = checked(archive / "preflight" / attempt)
    if (
        stage != reconstruct(folder, day=PRELIMINARY, kind="preliminary")
        or stage["status"] != "verified"
    ):
        raise ValueError("Preliminary productivity baseline differs from the original receipts")
    return {**stage, "archive": attempt, "available_at_utc": available.isoformat()}


def stage_baseline(archive, clock):
    if not schedule_clock(PRELIMINARY) <= clock < RELEASE:
        raise ValueError("Stage the preliminary productivity baseline before the revised release")
    existing = load_baseline(archive, clock)
    if existing is not None:
        return existing
    report = receipts.preflight(
        archive,
        clock,
        lambda folder, started: capture(folder, started, PRELIMINARY),
        lambda folder: reconstruct(folder, day=PRELIMINARY, kind="preliminary"),
    )
    if report["status"] != "verified":
        return report
    path = baseline_path(archive)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    publish_timed_report(path, report)
    return load_baseline(archive, now_utc())


def replay(archive, folder, cutoff):
    baseline = load_baseline(archive, cutoff)
    attempts = receipts.replay(folder, cutoff, SLOTS, reconstruct)
    if baseline is not None:
        for attempt in attempts.values():
            if attempt["status"] == "verified":
                try:
                    attempt["revision_percentage_points"] = revision(baseline, attempt)
                except ValueError as error:
                    attempt["comparison_error"] = str(error)
    return {
        **plan(),
        "as_of_utc": cutoff.isoformat(),
        "preliminary_baseline": baseline,
        "attempts": attempts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "stage-baseline", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past --as-of clock")
    try:
        archive = checked(_check(args.root, collection=True) / ARCHIVE)
        folder = checked(archive / "scheduled" / str(REVISED))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "stage-baseline":
            report = stage_baseline(archive, clock)
        elif args.mode == "run-due" and not receipts.run_due(
            folder, clock, SLOTS, capture, reconstruct
        ):
            report = {"status": "outside_capture_window"}
        else:
            report = replay(archive, folder, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "stage-baseline" and report["status"] != "verified")
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
