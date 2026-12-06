"""Verify revisions to counts in the archived Census business-formation cohort."""

import argparse
import csv
import json
import re
from calendar import month_abbr
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
from urllib.parse import urlencode

import audit_bfs_vintages as bfs
import scheduled_publisher_receipts as receipts
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/c28-business-formation-revisions-v1")
ALFRED = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
CENSUS_SERIES = f"{bfs.BFS}csv/bfs_monthly.csv"
SERIES = {
    "total": ("BABATOTALSAUS", "BA_BA"),
    "high_propensity": ("BAHBATOTALSAUS", "BA_HBA"),
    "planned_wages": ("BAWBATOTALSAUS", "BA_WBA"),
}
BASELINE = (bfs.MONTHS[0] - timedelta(days=1)).replace(day=1)
MONTHS = (BASELINE, *bfs.MONTHS)
MONTH_COLUMNS = tuple(month_abbr[number].lower() for number in range(1, 13))
UNREADABLE = (*bfs.UNREADABLE, csv.Error)


def cohort(source):
    if source["status"] != "verified" or set(source["editions"]) != {
        f"{month:%Y-%m}" for month in bfs.MONTHS
    }:
        raise ValueError("The verified Census editions must identify the full 2026 C28 cohort")
    return [
        date.fromisoformat(source["editions"][f"{month:%Y-%m}"]["release_date_et"])
        for month in bfs.MONTHS
    ]


def source_urls(days):
    urls = {}
    for name, (series, _) in SERIES.items():
        values = {
            "id": [series] * len(days),
            "vintage_date": [day.isoformat() for day in days],
            "cosd": [MONTHS[0].isoformat()] * len(days),
            "coed": [MONTHS[-1].isoformat()] * len(days),
        }
        query = urlencode({key: ",".join(items) for key, items in values.items()})
        urls[name] = f"{ALFRED}?{query}"
    return {**urls, "census-monthly": CENSUS_SERIES}


def count(value):
    if re.fullmatch(r"[1-9][0-9]*", value) is None:
        raise ValueError("Expected a positive integer business-application count")
    return int(value)


def alfred_counts(body, series, days):
    reader = csv.reader(StringIO(body.decode("utf-8-sig")), strict=True)
    if next(reader, None) != ["observation_date", *(f"{series}_{day:%Y%m%d}" for day in days)]:
        raise ValueError(f"ALFRED {series} does not identify all requested vintage dates")
    rows = {}
    for month, (label, *values) in zip(MONTHS, reader, strict=True):
        if label != month.isoformat() or len(values) != len(days):
            raise ValueError(f"ALFRED {series} rows differ from the requested reference months")
        first = 0 if month == BASELINE else bfs.MONTHS.index(month)
        if any(values[:first]):
            raise ValueError(f"ALFRED {series} contains a count before its scheduled first edition")
        rows[month] = {
            day: count(value) for day, value in zip(days[first:], values[first:], strict=True)
        }
    return rows


def census_counts(body):
    reader = csv.DictReader(StringIO(body.decode("utf-8-sig")), strict=True)
    if reader.fieldnames != ["sa", "naics_sector", "series", "geo", "year", *MONTH_COLUMNS]:
        raise ValueError("Census monthly file has an unexpected header")
    code_to_name = {code: name for name, (_, code) in SERIES.items()}
    counts = {name: {} for name in SERIES}
    for row in reader:
        code = row["series"]
        if (row["sa"], row["naics_sector"], row["geo"]) != (
            "A",
            "TOTAL",
            "US",
        ) or code not in code_to_name:
            continue
        year = int(row["year"])
        if year not in {month.year for month in MONTHS}:
            continue
        if year == bfs.MONTHS[-1].year and any(
            row[key] for key in MONTH_COLUMNS[bfs.MONTHS[-1].month :]
        ):
            raise ValueError(
                "Census monthly file has a newer edition than the bound October control"
            )
        series = counts[code_to_name[code]]
        for month in (item for item in MONTHS if item.year == year):
            if month in series:
                raise ValueError("Duplicate national seasonally adjusted Census monthly row")
            series[month] = count(row[MONTH_COLUMNS[month.month - 1]])
    if any(set(series) != set(MONTHS) for series in counts.values()):
        raise ValueError("Census monthly file does not cover all of the bound reference months")
    return counts


def confirms_change(printed, current, previous):
    """Compare a one-decimal publisher change with the contemporaneous count pair."""
    numerator = (current - previous) * 100
    tolerance = previous * Decimal("0.05")
    if printed["change_status"] == "below_reporting_threshold":
        return printed["published_monthly_change_percent"] is None and abs(numerator) < tolerance
    percentage = Decimal(printed["published_monthly_change_percent"])
    return abs(numerator - previous * percentage) <= tolerance


def compare(source, days, counts, october):
    if any(
        series[month][days[-1]] != october[name][month]
        for name, series in counts.items()
        for month in MONTHS
    ):
        raise ValueError("Census monthly file and the October ALFRED snapshot disagree")
    editions = {}
    for index, (prior, month, day) in enumerate(zip(MONTHS[:-1], bfs.MONTHS, days, strict=True)):
        label = f"{month:%Y-%m}"
        pdf = source["editions"][label]
        series_rows = {}
        for name, series in counts.items():
            published = pdf["seasonally_adjusted_us"][name]
            first, previous = series[month][day], series[prior][day]
            if first != published["current_count"] or not confirms_change(
                published, first, previous
            ):
                raise ValueError(f"{label} {name} ALFRED counts differ from the dated Census PDF")
            series_rows[name] = {
                "first_edition_count": first,
                "prior_month_count_in_first_edition": previous,
                "published_monthly_change_percent": published["published_monthly_change_percent"],
                "change_status": published["change_status"],
                "later_vintages": {
                    vintage.isoformat(): {
                        "count": series[month][vintage],
                        "revision_from_first_count": series[month][vintage] - first,
                    }
                    for vintage in days[index + 1 :]
                },
            }
        editions[label] = {
            "release_date_et": day.isoformat(),
            "annual_update_printed": pdf["annual_update_printed"],
            "series": series_rows,
        }
    return editions


def reconstruct(folder, census_folder, cutoff):
    source = bfs.verify(census_folder, cutoff)
    days = cohort(source)
    urls = source_urls(days)

    def parse(*bodies):
        pages = dict(zip(urls, bodies, strict=True))
        vintage_counts = {
            name: alfred_counts(pages[name], code, days) for name, (code, _) in SERIES.items()
        }
        return {
            "scope": "c28_census_business_formation_count_revisions",
            "census_report_sha256": source["report_sha256"],
            "census_report_available_at_utc": source["available_at_utc"],
            "source_urls": urls,
            "editions": compare(
                source, days, vintage_counts, census_counts(pages["census-monthly"])
            ),
        }

    report = receipts.reconstruct(folder, urls, parse, UNREADABLE)
    if stamp(report["started_at_utc"]) < stamp(source["available_at_utc"]):
        raise ValueError("Revision capture predates the bound Census edition report")
    return report


def verify(folder, census_folder, cutoff):
    observation = read_timed_report(checked(folder / "observation.json"), cutoff)
    if observation is None:
        return {"status": "not_observed"}
    raw, available = observation
    report = json.loads(raw)
    if (
        report != reconstruct(folder, census_folder, available)
        or stamp(report["last_source_received_at_utc"]) > available
    ):
        raise ValueError("C28 revision report differs from its receipts or publication clock")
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
    parser.add_argument("--census-archive", required=True)
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or args.as_of > clock):
        parser.error("Only verify accepts a past cutoff")
    try:
        root = _check(args.root, collection=True)
        census_folder = bfs.attempt(checked(root / bfs.ARCHIVE), args.census_archive)
        archive = checked(root / ARCHIVE)
        if args.mode == "collect":
            urls = source_urls(cohort(bfs.verify(census_folder, clock)))
            collected = receipts.preflight(
                archive,
                clock,
                lambda folder, started: receipts.capture(folder, urls, started, request),
                lambda folder: reconstruct(folder, census_folder, now_utc()),
            )
            report = verify(bfs.attempt(archive, collected["archive"]), census_folder, now_utc())
        else:
            report = verify(bfs.attempt(archive, args.archive), census_folder, args.as_of or clock)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
