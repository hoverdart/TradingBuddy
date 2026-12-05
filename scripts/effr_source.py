"""Validate dated observations from a New York Fed reference-rate endpoint."""

import json
from datetime import date
from decimal import Decimal

NY_FED = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"
SOFR_NY_FED = "https://markets.newyorkfed.org/api/rates/secured/sofr/search.json"


def current_rows(body, start, end, *, rate_type="EFFR", allow_empty=False):
    records = json.loads(body, parse_float=Decimal)["refRates"]
    if not isinstance(records, list):
        raise ValueError(f"New York Fed {rate_type} records must be a list")
    rates = {}
    for row in records:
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
    if not rates and not allow_empty:
        raise ValueError(f"New York Fed returned no {rate_type} records")
    return rates
