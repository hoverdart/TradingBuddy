"""Audit all first-session SIP opening marks in the cohort's first full year."""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

from check_sector_data_pilot import ARCHIVE as PILOT
from check_sector_data_pilot import (
    SYMBOLS,
    archived_pages,
    bar_status,
    market_rows,
    requests_for,
)
from probe_sector_quote_clock import (
    PILOT_COVERAGE_HASH,
    WINDOW,
    checked_path,
    cohort_status,
    joint_event_time,
)

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-monthly-coverage-v1")


def monthly_clocks():
    calendar = schedule("2018-06-01", "2019-12-31")
    months = calendar.groupby(calendar.index.to_period("M"))
    ends = {month: values.index[-1] for month, values in months}
    return {
        str(values.index[0].date()): (
            values.open.iloc[0] + timedelta(minutes=2),
            tuple(ends[month - offset] for offset in range(7, 0, -1)),
        )
        for month, values in months
        if month.year == 2019
    }


def quote_checks(rows, mark):
    end = mark + WINDOW
    in_window = {}
    for symbol in SYMBOLS:
        if any(not mark <= event <= end for event, _ in rows[symbol]):
            raise ValueError("Historical quote outside the declared window")
        in_window[symbol] = [(event, row) for event, row in rows[symbol] if event < end]
    return {
        str(seconds): cohort_status(joint_event_time(in_window, mark + timedelta(seconds=seconds)))
        for seconds in range(1, 6)
    }


def audit(root, pilot_root, client=None):
    root, pilot_root = (_check(path, collection=True) for path in (root, pilot_root))
    if root == pilot_root or any("quarantine" not in path.parts for path in (root, pilot_root)):
        raise ValueError("Use separate quarantine directories for the two archives")
    manifest = checked_path(pilot_root / "coverage.json")
    if sha256(manifest) != PILOT_COVERAGE_HASH:
        raise ValueError("Changed January pilot coverage manifest")
    originals = json.loads(manifest.read_bytes())["source_hashes"]
    sources = {}

    def record(name, kind, request, original=None):
        if original is not None:
            path = checked_path(pilot_root / f"{original}.json")
            digest = sha256(path)
            if digest != originals[original]:
                raise ValueError(f"Changed January pilot evidence: {original}")
            rows = market_rows(archived_pages(path, kind, request, None), kind)
        else:
            path = checked_path(root / f"{name}.json")
            rows = market_rows(archived_pages(path, kind, request, client), kind)
            digest = sha256(path)
        sources[name] = {"original_january_pilot": original is not None, "sha256": digest}
        return rows

    clocks = monthly_clocks()
    month_ends = sorted({day for _, formation in clocks.values() for day in formation})
    first_session = next(iter(clocks))
    first_mark = clocks[first_session][0]
    formation = {}
    for name, kind, request in requests_for(month_ends, first_mark):
        if name == "opening-bar":
            break
        rows = record(name, kind, request, name if name in originals else None)
        mark = datetime.fromisoformat(request["start"])
        formation[name] = {symbol: bar_status(rows[symbol], mark, "c") for symbol in SYMBOLS}
    decisions = {}
    for day, (mark, window) in clocks.items():
        found = {}
        for name, kind, request in requests_for((), mark):
            if name == "actions":
                break
            source = name if day == first_session else None
            found[kind] = record(f"{day}-{name}", kind, request, source)
        dates = [str(stamp.date()) for stamp in window]
        gaps = {
            symbol: [d for d in dates if formation[d][symbol] != "present"] for symbol in SYMBOLS
        }
        decisions[day] = {
            "opening_at_utc": mark.isoformat(),
            "formation_dates_et": dates,
            "missing_formation": {symbol: missing for symbol, missing in gaps.items() if missing},
            "minute": {symbol: bar_status(found["bars"][symbol], mark, "o") for symbol in SYMBOLS},
            "quote_cutoffs": quote_checks(found["quotes"], mark),
        }
    return {
        "scope": "historical_coverage",
        "feed": "sip",
        "quote_receipt_times": "unknown",
        "formation": formation,
        "decisions": decisions,
        "source_hashes": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing 2019 snapshots")
    args = parser.parse_args()
    try:
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(ARCHIVE, PILOT, client)
        output = _check(ARCHIVE, collection=True) / "coverage.json"
        publish(checked_path(output), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
