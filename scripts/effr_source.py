"""Validate records from the New York Fed's EFFR endpoint."""

import json
from datetime import date
from decimal import Decimal

NY_FED = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"


def current_rows(body, start, end):
    rates = {}
    for row in json.loads(body, parse_float=Decimal)["refRates"]:
        effective = date.fromisoformat(row["effectiveDate"])
        rate = Decimal(str(row["percentRate"]))
        if (
            row["type"] != "EFFR"
            or effective in rates
            or not start <= effective <= end
            or not rate.is_finite()
        ):
            raise ValueError(f"Invalid or duplicate New York Fed EFFR record on {effective}")
        rates[effective] = (rate, row["revisionIndicator"])
    if not rates:
        raise ValueError("New York Fed returned no EFFR records")
    return rates
