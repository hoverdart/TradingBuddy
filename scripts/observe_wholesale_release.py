"""Capture and verify the December Census wholesale release and its advance baseline."""

import argparse
import json
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

import scheduled_publisher_receipts as receipts
from audit_eia_crude_inventory import decode_source
from audit_wholesale_vintages import (
    ADVANCE_INDEX,
    CALENDAR,
    CURRENT_PAGE,
    CURRENT_PDF,
    EASTERN,
    LATEST_FULL,
    UNREADABLE,
    archive_links,
    calendar_editions,
    corroborate_full,
    inventory_revision,
    parse_pdf,
)
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/census-wholesale-trade-v1")
MONTH = date(2026, 10, 1)
EDITION = f"{MONTH:%Y-%m}"
ADVANCE = datetime(2026, 11, 27, 8, 30, tzinfo=EASTERN)
RELEASE = datetime(2026, 12, 9, 10, tzinfo=EASTERN)
CONTROL = datetime(2026, 11, 9, 10, tzinfo=EASTERN)
SLOTS = receipts.release_slots(RELEASE)
SOURCES = {"current-html": CURRENT_PAGE, "current-pdf": CURRENT_PDF}
BASELINE_SOURCES = ("calendar", "advance-index", f"advance-{EDITION}")


def plan():
    return {
        "report_month": EDITION,
        "release_date_et": RELEASE.date().isoformat(),
        "scheduled_at_utc": RELEASE.astimezone(UTC).isoformat(),
        "slots": receipts.slot_plan(SLOTS),
    }


def load_baseline(folder, cutoff):
    published = read_timed_report(folder / "baseline.json", cutoff)
    if published is None:
        return None
    raw, available = published
    baseline = json.loads(raw)
    if baseline["edition"] != EDITION or not ADVANCE <= available < RELEASE:
        raise ValueError("The October advance baseline must be published before the full release")
    source_hashes = baseline["source_receipt_sha256"]
    if set(source_hashes) != set(BASELINE_SOURCES):
        raise ValueError("Unexpected October advance baseline source set")
    records = {}
    for name in BASELINE_SOURCES:
        receipt = checked(folder / f"{name}.json").read_bytes()
        if sha256(receipt).hexdigest() != source_hashes[name]:
            raise ValueError(f"October advance baseline receipt checksum mismatch for {name}")
        records[name] = json.loads(receipt)

    calendar, schedule_receipt = decode_source(records["calendar"], "calendar", CALENDAR, available)
    schedules = calendar_editions(calendar)
    if schedules["advance"][MONTH] != ADVANCE or schedules["full"][MONTH] != RELEASE:
        raise ValueError("The October advance and full release clocks differ from the calendar")
    index, discovery = decode_source(
        records["advance-index"], "advance-index", ADVANCE_INDEX, available
    )
    pdf_name = f"advance-{EDITION}"
    pdf, source = decode_source(
        records[pdf_name], pdf_name, archive_links(index, "advance")[MONTH], available
    )
    if stamp(source["received_at_utc"]) < ADVANCE:
        raise ValueError("The October advance PDF receipt predates its release")
    rebuilt = {
        "status": "verified",
        "scheduled_at_utc": ADVANCE.astimezone(UTC).isoformat(),
        "original_publication_at_utc": None,
        **parse_pdf(pdf, MONTH, ADVANCE, "advance"),
        "pdf": source,
        "discovery": discovery,
        "local_archive_retrieved_by_utc": max(
            stamp(item["received_at_utc"]) for item in (source, discovery, schedule_receipt)
        ).isoformat(),
    }
    if baseline["advance"] != rebuilt:
        raise ValueError("The October advance values differ from their original receipts")
    return {
        **rebuilt,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
    }


def capture(folder, started):
    receipts.capture(folder, SOURCES, started, request)


def reconstruct(folder, start=None, *, month=MONTH, scheduled=RELEASE):
    def verify(page, pdf):
        values = parse_pdf(pdf, month, scheduled, "full")
        corroborate_full(page, month, scheduled, values)
        return {"report_month": f"{month:%Y-%m}", **values}

    return receipts.reconstruct(folder, SOURCES, verify, UNREADABLE, start)


def run_due(folder, clock):
    return receipts.run_due(folder, clock, SLOTS, capture, reconstruct)


def replay(folder, baseline_folder, cutoff):
    baseline = load_baseline(baseline_folder, cutoff)
    attempts = receipts.replay(folder, cutoff, SLOTS, reconstruct)
    if baseline is not None:
        for attempt in attempts.values():
            if attempt["status"] == "verified":
                attempt["revision"] = inventory_revision(baseline, attempt)
    return {
        **plan(),
        "as_of_utc": cutoff.isoformat(),
        "advance_baseline": baseline,
        "attempts": attempts,
    }


def preflight(archive, baseline_folder, clock):
    baseline = load_baseline(baseline_folder, clock)
    if baseline is None:
        raise ValueError("The October advance baseline is unavailable for preflight")
    result = receipts.preflight(
        archive,
        clock,
        capture,
        lambda slot: reconstruct(slot, month=LATEST_FULL, scheduled=CONTROL),
    )
    return {**result, "advance_baseline": baseline}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past --as-of clock")
    try:
        archive = checked(_check(args.root, collection=True) / ARCHIVE)
        baseline = checked(archive / "baselines" / EDITION)
        folder = checked(archive / "scheduled" / str(RELEASE.date()))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = preflight(archive, baseline, clock)
        elif args.mode == "run-due" and not run_due(folder, clock):
            report = {"status": "outside_capture_window"}
        else:
            report = replay(folder, baseline, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "verified")
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
