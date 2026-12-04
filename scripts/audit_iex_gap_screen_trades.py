"""Check IEX-venue trades in the first minute of the frozen screen's bar gap."""

import argparse
import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_approved_feed_coverage import ARCHIVE
from audit_iex_opening_gap_trades import MINUTE, minute_parameters, trade_conditions
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import (
    archived_response_bytes,
    decode_archived_pages,
    market_rows,
    timestamp,
)
from compare_delayed_sip_trades import StockTradeHistory
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.alpaca_trade_window import trade_amounts, trade_id
from tradingbuddy.research.registration import publish

SCREEN_BARS_SHA256 = "03c4441a0f8b5728cf32ecb5f03e906c082580349b8717ceb80e85e17b11b7b2"
IEX_VENUE = "V"
FEEDS = ("iex", "sip")


class ScreenOpeningTradeHistory(StockTradeHistory):
    def __init__(self, credentials, request):
        super().__init__(credentials)
        self.feed = request["feed"]
        self.request = dict(request)

    def pages(self, kind, parameters):
        if parameters != self.request:
            raise ValueError("Expected the exact frozen-screen opening trade request")
        return super().pages(kind, parameters)


def opening_venue_counts(rows, opening, feed):
    previous = opening
    venue = []
    for stamp, row in rows:
        exchange = row["x"]
        if not previous <= stamp < opening + MINUTE or not isinstance(exchange, str):
            raise ValueError("Trade record falls outside the requested opening sequence")
        previous = stamp
        if exchange == IEX_VENUE:
            venue.append((stamp, row))
        elif feed == "iex":
            raise ValueError("IEX trade history yielded a different venue")

    status, odd_lots, other = trade_conditions(venue, opening)
    return {
        "all_records": len(rows),
        "iex_venue_records": len(venue),
        "iex_odd_lot_records": odd_lots,
        "iex_records_without_odd_lot_code": other,
        "iex_records_with_regular_sale_and_without_odd_lot_code": sum(
            (" " in row["c"] or "@" in row["c"]) and "I" not in row["c"] for _, row in venue
        ),
        "iex_venue_trade_status": status,
    }


def index_venue_trades(rows):
    records = {}
    for stamp, row in rows:
        if row["x"] != IEX_VENUE:
            continue
        key = trade_id(row, "i")
        if key in records:
            raise ValueError("Duplicate IEX trade ID in one symbol and feed")
        price, size = trade_amounts(row)
        records[key] = (stamp, price, size, tuple(row["c"]), row["z"])
    return records


def compare_venue_trades(iex, sip):
    shared = iex.keys() & sip.keys()
    exact = sum(iex[key] == sip[key] for key in shared)
    return {
        "exact_matches": exact,
        "shared_ids_with_differences": len(shared) - exact,
        "iex_only_ids": len(iex.keys() - sip.keys()),
        "sip_only_iex_venue_ids": len(sip.keys() - iex.keys()),
    }


def trade_history(path, feed, symbols, opening, credentials):
    if _check(path, collection=True) != path:
        raise ValueError("Screen trade archive path contains a symlink")
    request = {**minute_parameters(",".join(symbols), opening), "feed": feed}
    client = ScreenOpeningTradeHistory(credentials, request) if credentials is not None else None
    raw = archived_response_bytes(path, "trades", request, client)
    capture = json.loads(raw)
    payloads = decode_archived_pages(capture, path.name, "trades", request, parse_float=Decimal)
    rows = market_rows(payloads, "trades", symbols=symbols)
    clocks = [timestamp({"t": page["retrieved_at_utc"]}) for page in capture["pages"]]
    if (
        clocks != sorted(clocks)
        or clocks[0] < opening + MINUTE
        or clocks[-1] > pd.Timestamp.now(tz="UTC")
    ):
        raise ValueError("Trade archive retrieval receipts are outside the comparison clock")
    evidence = {
        "request": request,
        "archive_sha256": sha256(raw).hexdigest(),
        "page_receipts_utc": [clock.isoformat() for clock in clocks],
        "symbols": {
            symbol: opening_venue_counts(rows[symbol], opening, feed) for symbol in symbols
        },
    }
    return evidence, {symbol: index_venue_trades(rows[symbol]) for symbol in symbols}


def audit(archive, credentials):
    raw = safe_read(archive / "opening-gap-bar-timeframe-screen.json")
    if sha256(raw).hexdigest() != SCREEN_BARS_SHA256:
        raise ValueError("Opening trade window requires the retained frozen-screen bar diagnostic")
    prior = json.loads(raw)
    screen = prior["instrument_screen"]
    symbols = (*screen["candidates"], *screen["context"])
    day = prior["gap_session_et"]
    gap = prior["sessions"][day]
    if any(
        gap["1Min_all_hours"]["iex"]["symbols"][symbol]["records"]
        or gap["5Min"]["iex"]["symbols"][symbol]["records"]
        for symbol in symbols
    ):
        raise ValueError("Screen trade diagnostic requires a shared intraday bar gap")
    (session,) = schedule(day, day).itertuples()
    compared = {
        feed: trade_history(
            archive / "opening-gap-screen-trades" / day / f"{feed}.json",
            feed,
            symbols,
            session.open,
            credentials,
        )
        for feed in FEEDS
    }
    return {
        "scope": "iex_venue_trade_coverage_for_frozen_screen_bar_gap",
        "session_date_et": day,
        "opening_at_utc": session.open.isoformat(),
        "screen_bar_timeframe_sha256": SCREEN_BARS_SHA256,
        "iex_venue_code": IEX_VENUE,
        "feeds": {feed: evidence for feed, (evidence, _) in compared.items()},
        "same_venue_trade_identity": {
            symbol: compare_venue_trades(compared["iex"][1][symbol], compared["sip"][1][symbol])
            for symbol in symbols
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect absent scoped trade receipts")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = root / ARCHIVE
        if _check(archive, collection=True) != archive:
            raise ValueError("Screen trade audit path contains a symlink")
        credentials = Credentials.from_environment() if args.fetch else None
        report = audit(archive, credentials)
        target = archive / "opening-gap-screen-trade-reconciliation.json"
        if _check(target, collection=True) != target:
            raise ValueError("Screen trade output contains a symlink")
        publish(target, report)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    for feed, result in report["feeds"].items():
        for symbol, counts in result["symbols"].items():
            print(feed, symbol, json.dumps(counts, sort_keys=True))
    print(
        "same_venue_trade_identity", json.dumps(report["same_venue_trade_identity"], sort_keys=True)
    )


if __name__ == "__main__":
    main()
