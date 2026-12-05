"""Request and validate dated columns from ALFRED's public graph CSV."""

import csv
from datetime import date
from decimal import Decimal
from io import StringIO

BATCH_SIZE = 12  # Larger requests can return only a subset of the requested lines.


def release_dates(body, name):
    lines = body.decode("utf-8-sig").splitlines()
    if f"Release: {name}" not in lines or "Release Dates:" not in lines:
        raise ValueError(f"Unexpected ALFRED release calendar for {name}")
    marker = lines.index("Release Dates:")
    table = [line.strip() for line in lines[marker + 1 :] if line.strip()]
    if len(table) < 3 or table[0] != "----------" or table[-1] != "----------":
        raise ValueError("ALFRED release-date table is incomplete")
    dates = tuple(date.fromisoformat(line) for line in table[1:-1])
    if tuple(sorted(set(dates))) != dates:
        raise ValueError("ALFRED release dates are duplicated or unordered")
    return dates


def vintage_request(series, vintages, start, end):
    return {
        "id": ",".join([series] * len(vintages)),
        "cosd": ",".join([start.isoformat()] * len(vintages)),
        "coed": ",".join([end.isoformat()] * len(vintages)),
        "vintage_date": ",".join(day.isoformat() for day in vintages),
    }


def vintage_observations(body, series, vintages, start, end):
    rows = csv.reader(StringIO(body.decode("utf-8-sig")))
    expected = ["observation_date", *(f"{series}_{d:%Y%m%d}" for d in vintages)]
    if next(rows, None) != expected:
        raise ValueError(f"ALFRED did not return every requested {series} vintage in order")
    versions, seen = {vintage: {} for vintage in vintages}, set()
    for observed_date, *rates in rows:
        observed = date.fromisoformat(observed_date)
        if observed in seen or not start <= observed <= end or len(rates) != len(vintages):
            raise ValueError(f"Duplicate or malformed {series} row on {observed}")
        seen.add(observed)
        for vintage, rate in zip(vintages, rates, strict=True):
            if rate in ("", "."):
                continue
            value = Decimal(rate)
            if observed > vintage or not value.is_finite():
                raise ValueError(
                    f"Invalid {series} observation on {observed} for vintage {vintage}"
                )
            versions[vintage][observed] = value
    return versions
