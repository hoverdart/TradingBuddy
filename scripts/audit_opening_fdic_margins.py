"""Compare FDIC release vintages for an XLF opening research lead."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from check_forward_coverage import DEFAULT_ROOT
from fdic_margin_source import (
    ARCHIVE,
    PROFILE,
    linked_document,
    reconcile,
    source_document,
    verify_edition,
)
from opening_receipt_publication import checked
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.config import read_config
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

EDITIONS = ((2024, 4), *((2025, q) for q in range(1, 5)), *((2026, q) for q in range(1, 4)))


def original(folder, name, url, *, fetch):
    path = checked(folder / f"{name}.json")
    capture = fetch and not path.exists()
    record = request(url) if capture else json.loads(path.read_bytes())
    main, receipt = source_document(record, url, now_utc())
    if capture:
        publish(path, record)
    return main, receipt


def audit(folder, repo, *, fetch):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked(repo / "configs/experiment_v0.yaml"))["date_splits"]
    releases = {}
    prior = None
    for year, quarter in EDITIONS:
        edition = f"{year}-Q{quarter}"
        main, overview = original(
            folder, f"{edition}-overview", f"{PROFILE}-q{quarter}-{year}", fetch=fetch
        )
        press, press_receipt = original(
            folder, f"{edition}-press", linked_document(main, "press-releases"), fetch=fetch
        )
        briefing, briefing_receipt = original(
            folder, f"{edition}-briefing", linked_document(main, "speeches"), fetch=fetch
        )
        verify_edition(main, briefing, year, quarter)
        report = reconcile(main, press, briefing)
        released = date.fromisoformat(report["publisher_release_date"])
        if prior is not None and released <= prior[0]:
            raise ValueError("FDIC edition release dates are out of order")
        first = released + timedelta(days=1)
        opening = schedule(first.isoformat(), (first + timedelta(days=7)).isoformat()).index[0]
        day = opening.date().isoformat()
        split = next(
            (name for name in SPLITS if bounds[name]["start"] <= day <= bounds[name]["end"]), None
        )
        if (split is not None) != (opening in calendar.index):
            raise ValueError("FDIC candidate opening disagrees with the approved calendar")
        report.update(
            first_opening_after_release_date_et=day,
            approved_split=split,
            previous_edition_margin_percent=(prior[1] if prior else None),
            sources={"overview": overview, "press": press_receipt, "briefing": briefing_receipt},
            evidence_received_at_utc=max(
                stamp(receipt["received_at_utc"])
                for receipt in (overview, press_receipt, briefing_receipt)
            ).isoformat(),
        )
        releases[edition] = report
        prior = (released, report["industry_margin_percent"])
    return {
        "scope": "fdic_dated_release_coverage_only",
        "experiment_config_sha256": config_hash,
        "editions": releases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        folder = checked(args.root / ARCHIVE)
        result = audit(folder, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked(folder / "coverage.json"), result)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
