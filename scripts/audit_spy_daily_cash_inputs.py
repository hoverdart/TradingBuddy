"""Check date-vintage coverage for each calendar day between the SPY opening samples."""

import argparse
import csv
import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from io import StringIO
from itertools import batched
from pathlib import Path

import requests
from audit_sector_monthly_coverage import monthly_clocks
from audit_spy_cash_rate_coverage import (
    ALFRED,
    OBSERVATION_LOOKBACK,
    archived_response,
    vintage_rows,
)
from audit_spy_cash_rate_coverage import ARCHIVE as MONTHLY_ARCHIVE
from effr_source import NY_FED, current_rows
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-daily-cash-inputs-v1")
BATCH_SIZE = 12
DAY = timedelta(days=1)


def batch_vintages(body, vintages, start, end):
    reader = csv.reader(StringIO(body.decode("utf-8-sig")))
    if next(reader, None) != ["observation_date", *(f"EFFR_{day:%Y%m%d}" for day in vintages)]:
        raise ValueError("ALFRED did not return all requested EFFR vintage columns in order")
    observations = {day: {} for day in vintages}
    seen = set()
    for label, *values in reader:
        effective = date.fromisoformat(label)
        if not start <= effective <= end or effective in seen or len(values) != len(vintages):
            raise ValueError(f"Invalid ALFRED observation row on {label}")
        seen.add(effective)
        for vintage, value in zip(vintages, values, strict=True):
            if value in ("", "."):
                continue
            rate = Decimal(value)
            if effective >= vintage or not rate.is_finite():
                raise ValueError(f"Invalid ALFRED observation on {label} for vintage {vintage}")
            observations[vintage][effective] = rate
    return observations


def audit(root, *, fetch=False):
    root = _check(root, collection=True)
    monthly = {date.fromisoformat(day) for day in monthly_clocks()}
    start, last = min(monthly), max(monthly)
    lower = start - OBSERVATION_LOOKBACK
    days = (start + timedelta(days=i) for i in range((last - start).days + 1))
    checks, sources, month_matches = {}, {}, []

    def response(archive, name, url, params, *, fetch=False):
        path = checked_path(root / archive / f"{name}.json")
        body, sources[str(path.relative_to(root))] = archived_response(
            path, url, params, fetch=fetch
        )
        return body

    current = current_rows(
        response(
            MONTHLY_ARCHIVE,
            "ny-fed",
            NY_FED,
            {"startDate": lower.isoformat(), "endDate": last.isoformat(), "type": "rate"},
        ),
        lower,
        last,
    )
    for batch in batched(days, BATCH_SIZE):
        vintages = tuple(day - DAY for day in batch)
        first, end = batch[0] - OBSERVATION_LOOKBACK, batch[-1]
        name = f"alfred-{vintages[0]}-to-{vintages[-1]}"
        params = {
            "id": ",".join(["EFFR"] * len(batch)),
            "cosd": ",".join([first.isoformat()] * len(batch)),
            "coed": ",".join([end.isoformat()] * len(batch)),
            "vintage_date": ",".join(day.isoformat() for day in vintages),
        }
        body = response(ARCHIVE, name, ALFRED, params, fetch=fetch)
        observed = batch_vintages(body, vintages, first, end)
        for day, vintage in zip(batch, vintages, strict=True):
            lower = day - OBSERVATION_LOOKBACK
            rows = {
                effective: rate
                for effective, rate in observed[vintage].items()
                if effective >= lower
            }
            if day in monthly:
                solo_params = {
                    "id": "EFFR",
                    "cosd": lower.isoformat(),
                    "coed": day.isoformat(),
                    "vintage_date": vintage.isoformat(),
                }
                solo = response(MONTHLY_ARCHIVE, f"alfred-{vintage}", ALFRED, solo_params)
                if rows != vintage_rows(solo, vintage=vintage, start=lower, end=day):
                    raise ValueError(f"Batch disagrees with the archived single vintage for {day}")
                month_matches.append(day.isoformat())
            latest = max(rows, default=None)
            coincident = current.get(latest)
            checks[day.isoformat()] = {
                "prior_calendar_vintage": vintage.isoformat(),
                "latest_effective_date": latest.isoformat() if latest else None,
                "calendar_day_age": (day - latest).days if latest else None,
                "agrees_with_current_ny_fed": rows[latest] == coincident[0] if coincident else None,
            }
    return {
        "scope": "effr_daily_benchmark_input_coverage_only",
        "publication_time_resolution": "calendar_date_only",
        "daily_coverage": checks,
        "monthly_single_vintages_reconciled": month_matches,
        "source_hashes": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--fetch", action="store_true", help="Retrieve missing ALFRED batch archives"
    )
    args = parser.parse_args()
    try:
        report = audit(args.root, fetch=args.fetch)
        destination = checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json")
        publish(destination, report)
    except (
        InvalidOperation,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
