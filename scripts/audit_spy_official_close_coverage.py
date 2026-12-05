"""Check Arca official-close evidence across the fixed SPY monthly input grid."""

import argparse
import json
from decimal import InvalidOperation
from fractions import Fraction
from pathlib import Path

import pandas as pd
from audit_expiration_close_auctions import read_pages
from audit_sector_close_auctions import ARCA, arca_close, closing_rows
from audit_sector_high_coverage import daily_evidence, day_label
from audit_sector_monthly_coverage import monthly_clocks
from audit_spy_arca_after_close_trades import sale_condition_records
from audit_spy_arca_close import OFFICIAL_CLOSE
from audit_spy_volatility_inputs import ARCHIVE as MONTHLY_ARCHIVE
from audit_spy_volatility_inputs import (
    LAST_FORMATION,
    SOURCE,
    START,
    SYMBOL,
    daily_requests,
    formation_windows,
)
from check_sector_data_pilot import NEW_YORK, archived_pages, market_rows, positive, timestamp
from compare_delayed_sip_trades import SipTradeHistory, history_request
from observe_opening_auction_receipt import historical_auction_pages
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-official-close-coverage-v1")
INPUT_AUDIT_SHA256 = "47ef87c977f11f51b91671e90b284d341dcf2bb46062674c1102209c6692956e"
MINUTE = pd.Timedelta(minutes=1)


class AuctionHistory:
    def __init__(self, credentials):
        self.credentials = credentials

    def pages(self, kind, request):
        if kind != "auctions" or request != auction_request():
            raise ValueError("Expected the fixed SIP SPY auction request")
        return historical_auction_pages(request, self.credentials)


def auction_request():
    end = day_label(pd.Timestamp(LAST_FORMATION) + pd.Timedelta(days=1))
    return {
        **SOURCE,
        "start": day_label(pd.Timestamp(START)).isoformat(),
        "end": (end - pd.Timedelta(nanoseconds=1)).isoformat(),
    }


def official_close_evidence(rows, close, raw_price):
    first_minute, later = [], []
    for row in rows:
        if (row["x"], row["c"]) != (ARCA, OFFICIAL_CLOSE):
            continue
        event = timestamp(row)
        if (
            event < close
            or event.tz_convert(NEW_YORK).date() != close.tz_convert(NEW_YORK).date()
            or not positive(row.get("p"))
        ):
            raise ValueError("Invalid Arca official-close evidence for the session")
        group = first_minute if event < close + MINUTE else later
        group.append((event, Fraction(str(row["p"]))))
    return {
        "official_close_first_minute_events_utc": [event.isoformat() for event, _ in first_minute],
        "official_close_later_events_utc": [event.isoformat() for event, _ in later],
        "raw_bar_matches_first_minute_official_close": first_minute[0][1] == raw_price
        if len(first_minute) == 1 and raw_price is not None
        else None,
        "raw_bar_matches_later_official_close": later[0][1] == raw_price
        if len(later) == 1 and raw_price is not None
        else None,
    }


def compare_trade_sample(archive, name, start, client, reference_price, compared_condition):
    end = start + MINUTE
    request = {**history_request(start, end), "symbols": SYMBOL}
    path = checked_path(archive / f"{name}-trades.json")
    pages, evidence = read_pages(path, "trades", request, end, client)
    rows = market_rows(pages, "trades", symbols=(SYMBOL,))[SYMBOL]
    records = sale_condition_records(rows, start, end)
    matching = records[compared_condition]
    return {
        "source": evidence,
        "sip_trade_count": len(rows),
        "arca_conditions": {
            condition: [row["event_at_utc"] for row in items]
            for condition, items in records.items()
        },
        "compared_condition": compared_condition,
        "all_compared_prices_match_auction_archive": all(
            Fraction(row["price_usd"]) == reference_price for row in matching
        )
        if matching and reference_price is not None
        else None,
    }


def bound_daily_bars(root):
    monthly = checked_path(root / MONTHLY_ARCHIVE)
    receipt, raw = checked_path(monthly / "coverage.json"), checked_path(monthly / "raw.json")
    raw_hash = sha256(raw)
    if (
        sha256(receipt) != INPUT_AUDIT_SHA256
        or json.loads(receipt.read_bytes())["source_hashes"]["raw"] != raw_hash
    ):
        raise ValueError("Changed original SPY input coverage evidence")

    calendar = schedule(START, LAST_FORMATION)
    labels = {day_label(day): str(day.date()) for day in calendar.index}
    _, raw_request = next(daily_requests())
    raw_rows = market_rows(
        archived_pages(raw, "bars", raw_request, None), "bars", symbols=(SYMBOL,)
    )
    _, raw_closes = daily_evidence(raw_rows[SYMBOL], labels)
    return calendar, raw_closes, raw_hash


def bound_auctions(archive, close_by_date, credentials=None):
    auction_client = AuctionHistory(credentials) if credentials else None
    bounds = auction_request()
    payloads, evidence = read_pages(
        checked_path(archive / "auctions.json"),
        "auctions",
        bounds,
        pd.Timestamp(bounds["end"]),
        auction_client,
    )
    return closing_rows(payloads, close_by_date, symbols=(SYMBOL,))[SYMBOL], evidence


def audit(root, *, credentials=None):
    root = _check(root, collection=True)
    archive = checked_path(root / ARCHIVE)
    calendar, raw_closes, raw_hash = bound_daily_bars(root)
    close_by_date = {str(day.date()): close for day, close in calendar.close.items()}
    closing, evidence = bound_auctions(archive, close_by_date, credentials)
    sessions, closing_trade_prices = {}, {}
    for day, close in close_by_date.items():
        prices = closing.get(day, [])
        raw_price = raw_closes.get(day)
        status, delay, trade_price = arca_close(prices, close)
        closing_trade_prices[day] = trade_price
        sessions[day] = {
            "closing_trade_status": status,
            "closing_trade_event_delay_nanoseconds": delay,
            "raw_bar_matches_closing_trade": trade_price == raw_price
            if trade_price is not None and raw_price is not None
            else None,
            **official_close_evidence(prices, close, raw_price),
        }

    month_ends = [window[-1] for window in formation_windows(calendar, monthly_clocks()).values()]
    trade_client = SipTradeHistory(credentials) if credentials else None
    late_official = {}
    for day, session in sessions.items():
        late_events = session["official_close_later_events_utc"]
        if len(late_events) != 1:
            continue
        event = pd.Timestamp(late_events[0])
        start = event.floor("min")
        auction_price = next(
            Fraction(str(row["p"]))
            for row in closing[day]
            if (row["x"], row["c"]) == (ARCA, OFFICIAL_CLOSE) and timestamp(row) == event
        )
        late_official[day] = compare_trade_sample(
            archive, f"{start:%Y%m%dT%H%MZ}", start, trade_client, auction_price, "official_close"
        )
    return {
        "scope": "historical_spy_official_close_evidence_coverage",
        "feed": "sip",
        "original_market_receipt_times": "unknown",
        "source_hashes": {"raw_daily_bars": raw_hash, "input_audit": INPUT_AUDIT_SHA256},
        "auction_archive": evidence,
        "sessions": sessions,
        "formation_month_end_trade_samples": {
            day: compare_trade_sample(
                archive,
                day,
                close_by_date[day],
                trade_client,
                closing_trade_prices[day],
                "closing_trade",
            )
            for day in month_ends
        },
        "late_official_close_trade_samples": late_official,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--fetch", action="store_true", help="Retrieve missing historical SIP pages"
    )
    args = parser.parse_args()
    try:
        credentials = Credentials.from_environment() if args.fetch else None
        report = audit(args.root, credentials=credentials)
        path = checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage-v2.json")
        publish(path, report)
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
