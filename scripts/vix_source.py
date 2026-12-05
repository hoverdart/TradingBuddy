"""Read dated closing rows from Cboe's public VIX history export."""

import csv
from datetime import datetime
from decimal import Decimal
from io import StringIO

CBOE = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
CBOE_VIX9D = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX9D_History.csv"


def cboe_closes(body, start, end):
    reader = csv.DictReader(StringIO(body.decode("utf-8-sig")))
    if reader.fieldnames != ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]:
        raise ValueError("Unexpected Cboe VIX history schema")
    closes = {}
    for row in reader:
        day = datetime.strptime(row["DATE"], "%m/%d/%Y").date()
        if start <= day <= end:
            value = Decimal(row["CLOSE"])
            if day in closes or not value.is_finite() or value <= 0:
                raise ValueError(f"Duplicate or invalid Cboe VIX close on {day}")
            closes[day] = value
    return closes
