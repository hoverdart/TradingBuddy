"""Request and validate dated columns from ALFRED's public graph CSV."""

import csv
from datetime import date
from decimal import Decimal
from io import StringIO

BATCH_SIZE = 12  # Larger requests can return only a subset of the requested lines.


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
