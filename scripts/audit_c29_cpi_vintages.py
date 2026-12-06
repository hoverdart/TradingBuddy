"""Check dated BLS Table A rates against day-granular ALFRED CPI vintages."""

import argparse
import csv
import json
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
from urllib.parse import urlencode

import scheduled_publisher_receipts as receipts
from audit_nyfed_household_debt_context import attempt
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/c29-cpi-vintage-audit-v1")
ALFRED = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
BLS = "https://www.bls.gov/news.release/archives/"
SERIES = {"core": "CPILFESL", "goods": "CUSR0000SACL1E", "services": "CUSR0000SASLE"}
# Transcribed from the final two seasonally adjusted month columns of dated
# Table A, in core, goods, services order. Each pair is preceding, current.
TABLE_A = {
    date(2026, 2, 13): (("0.2", "0.3"), ("0.0", "0.0"), ("0.3", "0.4")),
    date(2026, 3, 11): (("0.3", "0.2"), ("0.0", "0.1"), ("0.4", "0.3")),
    date(2026, 4, 10): (("0.2", "0.2"), ("0.1", "0.1"), ("0.3", "0.2")),
    date(2026, 5, 12): (("0.2", "0.4"), ("0.1", "0.0"), ("0.2", "0.5")),
    date(2026, 6, 10): (("0.4", "0.2"), ("0.0", "-0.1"), ("0.5", "0.3")),
    date(2026, 7, 14): (("0.2", "0.0"), ("-0.1", "-0.1"), ("0.3", "0.0")),
    date(2026, 8, 12): (("0.0", "0.2"), ("-0.1", "0.2"), ("0.0", "0.2")),
    date(2026, 9, 11): (("0.2", "0.3"), ("0.2", "0.1"), ("0.2", "0.3")),
    date(2026, 10, 14): (("0.3", "0.3"), ("0.1", "0.3"), ("0.3", "0.4")),
    date(2026, 11, 10): (("0.3", "0.3"), ("0.3", "0.2"), ("0.4", "0.3")),
}
MONTHS = (date(2025, 11, 1), date(2025, 12, 1), *(date(2026, m, 1) for m in range(1, 11)))
DAY = timedelta(days=1)
VINTAGES = tuple(vintage for day in TABLE_A for vintage in (day - DAY, day))
# The graph CSV returned only 12 vintage columns when asked for all 20.
BATCHES = ((VINTAGES[:10], MONTHS[:7]), (VINTAGES[10:], MONTHS))
UNREADABLE = (OSError, ValueError, KeyError, TypeError, csv.Error)


def source_urls():
    urls = {}
    for name, series in SERIES.items():
        for number, (vintages, months) in enumerate(BATCHES, 1):
            copies = len(vintages)
            query = urlencode(
                {
                    "id": ",".join([series] * copies),
                    "vintage_date": ",".join(vintage.isoformat() for vintage in vintages),
                    "cosd": ",".join([months[0].isoformat()] * copies),
                    "coed": ",".join([months[-1].isoformat()] * copies),
                }
            )
            urls[f"{name}-{number}"] = f"{ALFRED}?{query}"
    return urls


def alfred_levels(body, series, vintages, months):
    reader = csv.reader(StringIO(body.decode("utf-8-sig")), strict=True)
    expected_header = ["observation_date", *(f"{series}_{day:%Y%m%d}" for day in vintages)]
    if next(reader, None) != expected_header:
        raise ValueError(f"ALFRED {series} does not identify the requested vintage dates")
    levels = {}
    first_vintage = dict(zip(MONTHS[2:], TABLE_A, strict=True))
    for month, row in zip(months, reader, strict=True):
        if len(row) != len(expected_header) or row[0] != month.isoformat():
            raise ValueError(f"ALFRED {series} rows differ from the requested months")
        readings = {}
        for day, value in zip(vintages, row[1:], strict=True):
            if day < first_vintage.get(month, vintages[0]):
                if value:
                    raise ValueError(f"ALFRED {series} shows {month:%Y-%m} before its release day")
            elif re.fullmatch(r"[0-9]+\.[0-9]{3}", value) and Decimal(value) > 0:
                readings[day] = Decimal(value)
            else:
                raise ValueError(f"ALFRED {series} lacks a positive {month:%Y-%m} index on {day}")
        levels[month] = readings
    return levels


def rounded_change(current, previous):
    percent = (current - previous) * 100 / previous
    return percent.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def comparisons(levels):
    editions = {}
    for index, (day, rows) in enumerate(TABLE_A.items()):
        two_months_back, previous, current = MONTHS[index : index + 3]
        series = {}
        for name, published in zip(SERIES, rows, strict=True):
            vintage = levels[name]
            pair = {}
            intervals = ((two_months_back, previous), (previous, current))
            for (start, end), printed in zip(intervals, published, strict=True):
                before, after = vintage[start][day], vintage[end][day]
                calculated = rounded_change(after, before)
                pair[f"{end:%Y-%m}"] = {
                    "published_monthly_change_percent": printed,
                    "alfred_rounded_change_percent": str(calculated or Decimal("0.0")),
                    "matches": calculated == Decimal(printed),
                    "prior_month_index": str(before),
                    "month_index": str(after),
                }
            series[name] = pair
        editions[f"{current:%Y-%m}"] = {
            "bls_table_a_url": f"{BLS}cpi_{day:%m%d%Y}.htm",
            "release_date_et": day.isoformat(),
            "alfred_prior_vintage_date": (day - DAY).isoformat(),
            "current_month_absent_in_prior_vintage": True,
            "series": series,
        }
    return editions


def reconstruct(folder):
    urls = source_urls()

    def audit(*bodies):
        pages = dict(zip(urls, bodies, strict=True))
        levels = {name: {} for name in SERIES}
        for name, series in SERIES.items():
            for number, (vintages, months) in enumerate(BATCHES, 1):
                batch = alfred_levels(pages[f"{name}-{number}"], series, vintages, months)
                for month, values in batch.items():
                    levels[name].setdefault(month, {}).update(values)
        editions = comparisons(levels)
        cells = [
            fields["matches"]
            for edition in editions.values()
            for series in edition["series"].values()
            for fields in series.values()
        ]
        return {
            "scope": "c29_cpi_table_a_daily_vintages",
            "publisher_reference": "manually_transcribed_dated_bls_table_a",
            "alfred_series": SERIES,
            "alfred_vintage_precision": "day",
            "historical_available_at_utc": None,
            "cells_compared": len(cells),
            "cells_matched": sum(cells),
            "editions": editions,
        }

    return receipts.reconstruct(folder, urls, audit, UNREADABLE)


def verify(folder, cutoff):
    observation = read_timed_report(checked(folder / "observation.json"), cutoff)
    if observation is None:
        return {"status": "not_observed"}
    raw, available = observation
    report = json.loads(raw)
    if report != reconstruct(folder) or stamp(report["last_source_received_at_utc"]) > available:
        raise ValueError("CPI vintage report differs from its receipts or publication clock")
    return {
        **report,
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("collect", "verify"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or args.as_of > clock):
        parser.error("Only verify accepts a past or present cutoff")
    try:
        root = checked(_check(args.root, collection=True) / ARCHIVE)
        if args.mode == "collect":
            collected = receipts.preflight(
                root,
                clock,
                lambda folder, started: receipts.capture(folder, source_urls(), started, request),
                reconstruct,
            )
            report = verify(attempt(root, collected["archive"]), now_utc())
        else:
            report = verify(attempt(root, args.archive), args.as_of or clock)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(
        report["status"] != "verified" or report["cells_matched"] != report["cells_compared"]
    )


if __name__ == "__main__":
    raise SystemExit(main())
