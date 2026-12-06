"""Observe the October Fed G.19 edition from the dated HTML and PDF endpoints."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import scheduled_publisher_receipts as receipts
from audit_g19_vintages import EASTERN, UNREADABLE, corroborate, dated_url, reference_month
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/fed-g19-release-v1")
RELEASE = datetime(2026, 12, 7, 15, tzinfo=EASTERN)
CONTROL = datetime(2026, 11, 6, 15, tzinfo=EASTERN)
SLOTS = receipts.release_slots(RELEASE)


def sources(release):
    url = dated_url(release)
    return {"dated-html": url, "dated-pdf": url + "g19.pdf"}


def plan():
    return {
        "report_month": f"{reference_month(RELEASE):%Y-%m}",
        "release_date_et": str(RELEASE.date()),
        "scheduled_at_utc": RELEASE.astimezone(UTC).isoformat(),
        "slots": receipts.slot_plan(SLOTS),
    }


def capture(folder, release, started):
    receipts.capture(folder, sources(release), started, request)


def reconstruct(folder, release, start=None):
    return receipts.reconstruct(
        folder,
        sources(release),
        lambda html, pdf: corroborate(html, pdf, release),
        UNREADABLE,
        start,
    )


def run_due(folder, clock):
    return receipts.run_due(
        folder,
        clock,
        SLOTS,
        lambda slot, started: capture(slot, RELEASE, started),
        lambda slot, start: reconstruct(slot, RELEASE, start),
    )


def replay(folder, cutoff):
    return {
        **plan(),
        "as_of_utc": cutoff.isoformat(),
        "attempts": receipts.replay(
            folder, cutoff, SLOTS, lambda slot, start: reconstruct(slot, RELEASE, start)
        ),
    }


def preflight(archive):
    return receipts.preflight(
        archive,
        now_utc(),
        lambda slot, started: capture(slot, CONTROL, started),
        lambda slot: reconstruct(slot, CONTROL),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("Only status accepts a past --as-of clock")
    try:
        archive = checked(_check(args.root, collection=True) / ARCHIVE)
        folder = checked(archive / "scheduled" / str(RELEASE.date()))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = preflight(archive)
        elif args.mode == "run-due" and not run_due(folder, now):
            report = {"status": "outside_capture_window"}
        else:
            report = replay(folder, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "verified")
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
