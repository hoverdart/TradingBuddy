"""Trace the public NYSE sample discrepancies using Tape B historical trade conditions."""

import argparse
import json
from collections import Counter
from decimal import InvalidOperation
from fractions import Fraction
from pathlib import Path

import pandas as pd
from audit_expiration_close_auctions import read_pages
from audit_sector_close_auctions import arca_close
from audit_sector_high_coverage import day_label
from audit_sector_nyse_eod_samples import ARCHIVE as SECTOR_SAMPLE_ARCHIVE
from audit_sector_nyse_eod_samples import bound_report, bound_sector_sip
from audit_spy_nyse_eod_samples import ARCHIVE as NYSE_SAMPLE_ARCHIVE
from audit_spy_official_close_coverage import ARCHIVE as SPY_AUCTION_ARCHIVE
from audit_spy_official_close_coverage import bound_auctions, bound_daily_bars
from check_sector_data_pilot import market_rows
from compare_delayed_sip_trades import SipTradeHistory, history_request
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.research.alpaca_trade_window import trade_amounts, trade_id
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/nyse-eod-sip-close-conditions-v1")
SPY_SAMPLE_HASH = "d0fcb14813180d41df433558e6c0d522a38deaf896268d315b439c32fad52396"
SECTOR_SAMPLE_HASH = "754a296cb5226a5a9a2c13f8b98a25e62dade1a4ae2f76785583091d09e3ac6b"
UPDATE_CLOSE = frozenset(" EFKLOX569")
FIRST_ONLY = frozenset("PZ4")
SKIP_CLOSE = frozenset("BCHIMNQRTUV7")


def close_condition(conditions):
    if not isinstance(conditions, list) or not all(isinstance(code, str) for code in conditions):
        raise ValueError("Malformed trade conditions")
    codes = set(conditions)
    if codes & SKIP_CLOSE:
        return "excluded"
    if not codes or codes - (UPDATE_CLOSE | FIRST_ONLY):
        return "unknown"
    return "first_only" if codes & FIRST_ONLY else "updates_close"


def trace_rows(rows, start, end, raw_close, arca_price):
    previous = start
    identities, counts = {}, Counter()
    repeats = 0
    latest_event, latest_rows, last_unknown = None, [], None
    for event, row in rows:
        if not previous <= event < end or row["z"] != "B":
            raise ValueError("Unexpected SPY or sector trade clock or tape")
        previous = event
        condition = close_condition(row["c"])
        price, shares = trade_amounts(row)
        identity = (row["x"], trade_id(row, "i"))
        terms = (price, shares, frozenset(row["c"]))
        if identity in identities:
            if identities[identity] != terms:
                raise ValueError("Conflicting terms share a trade identity in the close trace")
            repeats += 1
        identities[identity] = terms
        counts[condition] += 1
        if condition == "unknown":
            last_unknown = event
        if condition != "updates_close":
            continue
        if event != latest_event:
            latest_event, latest_rows = event, []
        latest_rows.append(row)

    prices = {Fraction(str(row["p"])) for row in latest_rows}
    resolved = len(prices) == 1 and (last_unknown is None or last_unknown < latest_event)
    return {
        "count_by_daily_close_condition": dict(counts),
        "repeated_trade_records_with_consistent_terms": repeats,
        "last_unknown_condition_event_utc": last_unknown.isoformat() if last_unknown else None,
        "last_close_updating_event_utc": latest_event.isoformat() if latest_event else None,
        "last_close_updating_trades": [
            {"venue": row["x"], "trade_id": trade_id(row, "i"), "conditions": row["c"]}
            for row in latest_rows
        ],
        "matches_raw_daily_bar": raw_close in prices if resolved else None,
        "matches_nyse_primary_close": arca_price in prices if resolved else None,
    }


def trace_case(archive, symbol, day, close, raw, auctions, client):
    status, delay, arca_price = arca_close(auctions, close)
    if status != "present" or raw == arca_price:
        raise ValueError(
            f"Expected an Arca closing trade and a divergent raw bar for {day} {symbol}"
        )
    start = close - pd.Timedelta(minutes=1)
    end = day_label(pd.Timestamp(day) + pd.Timedelta(days=1))
    request = {**history_request(start, end), "symbols": symbol}
    path = checked_path(archive / f"{day}-{symbol}.json")
    pages, evidence = read_pages(path, "trades", request, end, client)
    rows = market_rows(pages, "trades", symbols=(symbol,))[symbol]
    return {
        "session_et": day,
        "symbol": symbol,
        "source": evidence,
        "scheduled_close_utc": close.isoformat(),
        "arca_closing_trade_event_utc": (close + pd.Timedelta(nanoseconds=delay)).isoformat(),
        **trace_rows(rows, start, end, raw, arca_price),
    }


def audit(root, client=None):
    root = _check(root, collection=True)
    archive = checked_path(root / ARCHIVE)
    spy = bound_report(root / NYSE_SAMPLE_ARCHIVE / "coverage.json", SPY_SAMPLE_HASH)
    sector = bound_report(root / SECTOR_SAMPLE_ARCHIVE / "coverage.json", SECTOR_SAMPLE_HASH)
    calendar, spy_raw, raw_hash = bound_daily_bars(root)
    spy_closes = {str(day.date()): close for day, close in calendar.close.items()}
    spy_auctions, auction_evidence = bound_auctions(
        checked_path(root / SPY_AUCTION_ARCHIVE), spy_closes
    )
    if (
        raw_hash != spy["source_hashes"]["raw_daily_bars"]
        or auction_evidence["archive_sha256"] != spy["source_hashes"]["sip_auction_archive"]
    ):
        raise ValueError("Changed SPY inputs used by the exchange report comparison")
    sector_closes, sector_raw, sector_auctions, sector_sources = bound_sector_sip(root)
    if any(sector["source_hashes"][name] != digest for name, digest in sector_sources.items()):
        raise ValueError("Changed sector inputs used by the exchange report comparison")

    cases = [
        trace_case(archive, "SPY", day, spy_closes[day], spy_raw[day], spy_auctions[day], client)
        for day, row in spy["date_coverage"].items()
        if row["nyse_primary_matches_sip_raw_daily_bar"] is False
        and row["nyse_primary_matches_arca_closing_trade"] is True
    ]
    cases.extend(
        trace_case(
            archive,
            symbol,
            day,
            sector_closes[day],
            sector_raw[symbol][day],
            sector_auctions[symbol][day],
            client,
        )
        for day, funds in sector["date_coverage"].items()
        for symbol, row in funds.items()
        if row["nyse_primary_matches_raw_sip_daily_bar"] is False
        and row["nyse_primary_matches_arca_closing_trade"] is True
    )
    return {
        "scope": "historical_tape_b_close_condition_trace",
        "original_market_receipt_times": "unknown",
        "sample_report_hashes": {"spy": SPY_SAMPLE_HASH, "sector": SECTOR_SAMPLE_HASH},
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true", help="Archive missing SIP trade windows")
    args = parser.parse_args()
    try:
        client = SipTradeHistory(Credentials.from_environment()) if args.fetch else None
        report = audit(args.root, client)
        path = checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json")
        publish(path, report)
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
