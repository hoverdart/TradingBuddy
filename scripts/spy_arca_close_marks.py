"""Keep SPY closing trades and official-close records distinct."""

from collections import Counter
from decimal import Decimal

import pandas as pd
from check_sector_data_pilot import timestamp
from market_quote_fields import positive

MARK_CODES = {"6": "closing_trade", "M": "official_close"}
MINUTE = pd.Timedelta(minutes=1)


def first_minute_arca_records(rows, close, *, received=None):
    """Historical daily pages may include marks outside the first closing minute."""
    events = []
    for row in rows:
        condition = row["c"]
        if row["x"] != "P" or condition not in MARK_CODES:
            continue
        event = timestamp(row)
        if not close <= event < close + MINUTE:
            if received is not None:
                raise ValueError("Arca closing mark falls outside its requested minute")
            continue
        if received is not None and event > received:
            raise ValueError("Arca closing mark postdates its HTTP receipt")
        price, size = row["p"], row["s"]
        size_is_valid = (
            type(size) is int and size >= 100
            if condition == "6"
            else (type(size) is int and size == 0) or positive(size)
        )
        if not positive(price) or not size_is_valid:
            raise ValueError("Invalid Arca closing mark price or reported size")
        events.append((condition, event, Decimal(str(price)), Decimal(str(size))))
    return events


def arca_mark_comparison(events):
    marks = {}
    for code, name in MARK_CODES.items():
        counts = Counter(
            (event, price, size) for kind, event, price, size in events if kind == code
        )
        marks[name] = {
            "status": "missing" if not counts else "unique" if len(counts) == 1 else "ambiguous",
            "records": [
                {
                    "event_at_utc": event.isoformat(),
                    "price": format(price.normalize(), "f"),
                    "reported_size": format(size.normalize(), "f"),
                    "occurrences": count,
                }
                for (event, price, size), count in sorted(counts.items())
            ],
        }
    trade, official = marks["closing_trade"], marks["official_close"]
    relation = "unresolved"
    if trade["status"] == official["status"] == "unique":
        relation = (
            "agree" if trade["records"][0]["price"] == official["records"][0]["price"] else "differ"
        )
    return {**marks, "price_relation": relation}
