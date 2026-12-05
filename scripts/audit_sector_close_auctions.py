"""Reconcile archived sector closing-trade evidence with raw daily SIP bars."""

import argparse
import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

import pandas as pd
from audit_sector_high_coverage import ARCHIVE as DAILY_ARCHIVE
from audit_sector_high_coverage import (
    END,
    START,
    daily_evidence,
    day_label,
    formation_windows,
    source_requests,
)
from check_sector_data_pilot import (
    NEW_YORK,
    SYMBOLS,
    archived_pages,
    market_rows,
    positive,
    timestamp,
)
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-close-auction-coverage-v1")
DAILY_HASH = "b01b7dd387acf04fa4e012e1de9fff56dac4e9bfbef9c9df71994b2caff71bc9"
ARCA = "P"
CLOSING_TRADE = "6"
ROUND_LOT = 100
ONE_SECOND = 1_000_000_000


def auction_request():
    next_date = pd.Timestamp(END) + pd.Timedelta(days=1)
    return {
        "symbols": ",".join(SYMBOLS),
        "start": day_label(pd.Timestamp(START)).isoformat(),
        "end": (day_label(next_date) - pd.Timedelta(nanoseconds=1)).isoformat(),
        "feed": "sip",
        "limit": 10000,
        "sort": "asc",
        "asof": "-",
    }


def closing_rows(payloads, calendar, *, symbols=SYMBOLS):
    by_symbol = defaultdict(dict)
    for payload in payloads:
        batch = payload["auctions"]
        if batch is None:
            continue
        if not isinstance(batch, dict) or set(batch) - set(symbols):
            raise ValueError("Unexpected auction batch or symbol")
        for symbol, rows in batch.items():
            for row in rows:
                day = row["d"]
                if day not in calendar or day in by_symbol[symbol]:
                    raise ValueError("Duplicate or off-calendar auction date")
                by_symbol[symbol][day] = row["c"] or []
    return by_symbol


def arca_close(rows, scheduled_close):
    matching = [row for row in rows if (row["x"], row["c"]) == (ARCA, CLOSING_TRADE)]
    if len(matching) != 1:
        return ("ambiguous" if matching else "missing"), None, None
    row = matching[0]
    event = timestamp(row)
    delay = event - scheduled_close
    if (
        delay < pd.Timedelta(0)
        or event.tz_convert(NEW_YORK).date() != scheduled_close.tz_convert(NEW_YORK).date()
        or not positive(row.get("p"))
        or type(row.get("s")) is not int
        or row["s"] < ROUND_LOT
    ):
        return "unusable", None, None
    return "present", delay.value, Fraction(str(row["p"]))


def audit(root, daily):
    root, daily = (_check(path, collection=True) for path in (root, daily))
    receipt = checked_path(daily / "coverage.json")
    raw = checked_path(daily / "raw.json")
    raw_hash = sha256(raw)
    if (
        sha256(receipt) != DAILY_HASH
        or json.loads(receipt.read_bytes())["source_hashes"]["raw"] != raw_hash
    ):
        raise ValueError("Changed daily coverage evidence")
    auction = checked_path(root / "auctions.json")
    if not auction.is_file():
        raise ValueError("Missing saved SIP auction archive")
    _, kind, parameters = next(source_requests())
    raw_rows = market_rows(archived_pages(raw, kind, parameters, None), kind)
    sessions = schedule(START, END)
    calendar = {str(day.date()): close for day, close in sessions.close.items()}
    dates = {day_label(day): str(day.date()) for day in sessions.index}
    rows = closing_rows(archived_pages(auction, "auctions", auction_request(), None), calendar)

    counts, missing, late = Counter(), Counter(), defaultdict(dict)
    unsupported = defaultdict(set)
    for symbol in SYMBOLS:
        _, daily_closes = daily_evidence(raw_rows[symbol], dates)
        for day, close in calendar.items():
            status, delay, price = arca_close(rows[symbol].get(day, []), close)
            counts[status] += 1
            if status != "present":
                missing[symbol] += 1
                unsupported[day].add(symbol)
                continue
            counts[
                "daily_close_identical" if daily_closes[day] == price else "daily_close_differs"
            ] += 1
            if delay > ONE_SECOND:
                late[day][symbol] = delay
    return {
        "scope": "historical_closing_trade_reconciliation",
        "original_receipt_times": "unknown",
        "source_hashes": {"auction": sha256(auction), "daily_raw": raw_hash},
        "expected_observations": len(SYMBOLS) * len(calendar),
        "counts": dict(counts),
        "missing_or_invalid_by_symbol": dict(missing),
        "nanoseconds_after_close_over_one_second": dict(late),
        "formation_windows": {
            date: {
                "missing_or_invalid_marks": sum(
                    len(unsupported.get(str(day.date()), ())) for day in window
                ),
                "sessions_with_prints_over_one_second": [
                    str(day.date()) for day in window if str(day.date()) in late
                ],
            }
            for date, window in formation_windows().items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        report = audit(ARCHIVE, DAILY_ARCHIVE)
        archive = _check(ARCHIVE, collection=True)
        publish(checked_path(archive / "coverage.json"), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
