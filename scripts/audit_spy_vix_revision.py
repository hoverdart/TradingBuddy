"""Bracket the observed ALFRED revision for the November 2009 VIX close."""

import argparse
import json
from datetime import date, timedelta
from decimal import InvalidOperation
from itertools import batched, pairwise
from pathlib import Path

from audit_spy_daily_vix_inputs import BATCH_SIZE, vintage_request
from audit_spy_vix_inputs import ALFRED, alfred_vintage_closes, archived_response
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-vix-revision-v1")
OBSERVATION = date(2009, 11, 27)


def transition(values):
    changes = [(old, new) for old, new in pairwise(values) if values[old] != values[new]]
    if len(changes) != 1:
        raise ValueError("Expected one VIX value transition in the sampled vintages")
    return changes[0]


def audit(root, *, fetch=False):
    archive = checked_path(_check(root, collection=True) / ARCHIVE)
    sources = {}

    def read(name, dates):
        body, sources[name] = archived_response(
            checked_path(archive / f"{name}.json"),
            ALFRED,
            vintage_request(dates, OBSERVATION, OBSERVATION),
            fetch=fetch,
            source="VIX",
        )
        rows = alfred_vintage_closes(body, dates, start=OBSERVATION, end=OBSERVATION)
        return {vintage: data[OBSERVATION] for vintage, data in rows.items()}

    annual = read("annual-2019-2026", tuple(date(year, 1, 1) for year in range(2019, 2027)))
    old_year, new_year = transition(annual)
    dates = (*(date(old_year.year, month, 1) for month in range(1, 13)), new_year)
    monthly = {}
    for group in batched(dates, BATCH_SIZE):
        monthly.update(read(f"monthly-{group[0]}-to-{group[-1]}", group))
    if monthly[old_year] != annual[old_year] or monthly[new_year] != annual[new_year]:
        raise ValueError("Annual and monthly VIX vintage values disagree")
    old_month, new_month = transition(monthly)
    daily = {}
    day_range = (old_month + timedelta(days=i) for i in range((new_month - old_month).days + 1))
    for group in batched(day_range, BATCH_SIZE):
        daily.update(read(f"daily-{group[0]}-to-{group[-1]}", group))
    if daily[old_month] != monthly[old_month] or daily[new_month] != monthly[new_month]:
        raise ValueError("Monthly and daily VIX vintage values disagree")
    old, new = transition(daily)
    return {
        "scope": "vix_close_revision_in_sampled_alfred_vintages",
        "observation_date": OBSERVATION.isoformat(),
        "last_old_vintage_in_daily_window": old.isoformat(),
        "old_value": str(daily[old]),
        "first_new_vintage_in_daily_window": new.isoformat(),
        "new_value": str(daily[new]),
        "values_by_vintage": {
            label: {day.isoformat(): str(value) for day, value in rows.items()}
            for label, rows in (("annual", annual), ("monthly", monthly), ("daily", daily))
        },
        "vintage_resolution": "calendar_date_only",
        "source_hashes": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "revision.json"), report)
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
