"""Validate dated observations from a New York Fed reference-rate endpoint."""

import json
from datetime import date
from decimal import Decimal

NY_FED = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"


def current_rows(body, start, end, *, rate_type="EFFR"):
    rates = {}
    for row in json.loads(body, parse_float=Decimal)["refRates"]:
        effective = date.fromisoformat(row["effectiveDate"])
        rate = Decimal(str(row["percentRate"]))
        if (
            row["type"] != rate_type
            or effective in rates
            or not start <= effective <= end
            or not rate.is_finite()
        ):
            raise ValueError(f"Invalid or duplicate New York Fed {rate_type} record on {effective}")
        rates[effective] = (rate, row["revisionIndicator"])
    if not rates:
        raise ValueError(f"New York Fed returned no {rate_type} records")
    return rates
