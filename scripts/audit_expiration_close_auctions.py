"""Reconcile Arca closing auction records with SIP prints on the C10 dates."""

import argparse
import base64
import json
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_expiration_close_quotes import EXPIRATIONS, SYMBOLS, checked, session_windows
from audit_sector_close_auctions import ARCA, CLOSING_TRADE
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import (
    archived_response_bytes,
    decode_archived_pages,
    market_rows,
    positive,
    timestamp,
)
from compare_delayed_sip_trades import SipTradeHistory
from observe_expiration_close_quotes import SESSIONS
from observe_opening_auction_receipt import auction_request
from observe_opening_auction_receipt import fetch as fetch_auctions
from opening_quote_clock import MINUTE

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, Page
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/expiration-close-auctions-v1")
HISTORICAL_DAYS = tuple(
    day for expiry in EXPIRATIONS for day in (expiry - timedelta(days=7), expiry)
)
KINDS = ("auctions", "trades")


class ClosingHistory(SipTradeHistory):
    def __init__(self, credentials, *, symbols=SYMBOLS):
        super().__init__(credentials)
        self.credentials = credentials
        self.symbols = symbols

    def pages(self, kind, parameters):
        if kind != "auctions":
            yield from super().pages(kind, parameters)
            return
        start = pd.Timestamp(parameters["start"])
        if parameters != auction_request(start, symbols=self.symbols):
            raise ValueError("Expected a one-minute SIP auction request")
        pages, error = fetch_auctions(start, self.credentials, symbols=self.symbols)
        if error is not None:
            status = pages[-1]["http_status"] if pages else None
            raise ValueError(f"SIP auction history failed ({error}, HTTP status {status})")
        for page in pages:
            body = base64.b64decode(page["body"], validate=True)
            if page["http_status"] != 200 or sha256(body).hexdigest() != page["sha256"]:
                raise ValueError("SIP auction response status or checksum disagrees")
            yield Page(body, json.loads(body), page["request"], page["received_at_utc"])


def request_bounds(session):
    _, close = session_windows(session)["final_regular_minute"]
    return close, close + MINUTE, auction_request(close)


def read_pages(path, kind, request, end, client):
    raw = archived_response_bytes(checked(path), kind, request, client)
    capture = json.loads(raw)
    pages = list(decode_archived_pages(capture, path.name, kind, request, parse_float=Decimal))
    clocks = [timestamp({"t": page["retrieved_at_utc"]}) for page in capture["pages"]]
    if clocks != sorted(clocks) or not end < clocks[0] <= clocks[-1] <= pd.Timestamp.now(tz="UTC"):
        raise ValueError("Historical receipt clocks disagree with the observation window")
    return pages, {
        "archive_sha256": sha256(raw).hexdigest(),
        "page_receipts_utc": [clock.isoformat() for clock in clocks],
        "request": request,
    }


def auction_rows(pages, session):
    close_rows = {}
    for page in pages:
        batch = page["auctions"] or {}
        if not isinstance(batch, dict) or set(batch) - set(SYMBOLS):
            raise ValueError("Unexpected closing auction batch")
        for symbol, days in batch.items():
            for row in days:
                if row["d"] != session.isoformat() or symbol in close_rows:
                    raise ValueError("Unexpected or duplicate closing auction session")
                close_rows[symbol] = [
                    item
                    for item in (row["c"] or [])
                    if (item["x"], item["c"]) == (ARCA, CLOSING_TRADE)
                ]
    return close_rows


def marked_trades(pages, start, end):
    result = {}
    for symbol, rows in market_rows(pages, "trades", symbols=SYMBOLS).items():
        if any(not start <= event < end for event, _ in rows):
            raise ValueError("SIP trades fall outside the closing print window")
        selected = []
        for _, row in rows:
            conditions = row["c"]
            if not isinstance(conditions, list) or not all(
                isinstance(code, str) for code in conditions
            ):
                raise ValueError("Invalid trade condition list")
            if row["x"] == ARCA and CLOSING_TRADE in conditions:
                selected.append(row)
        result[symbol] = selected
    return result


def summarize(rows, close, end):
    count = len(rows)
    if count != 1:
        return {"status": "ambiguous" if count else "missing", "candidate_count": count}
    (row,) = rows
    event, shares = timestamp(row), row.get("s")
    if (
        not close <= event < end
        or type(shares) is not int
        or shares <= 0
        or not positive(row.get("p"))
    ):
        return {"status": "unusable", "candidate_count": 1}
    return {
        "status": "observed",
        "candidate_count": 1,
        "event_utc": event.isoformat(),
        "event_ns_after_scheduled_close": (event - close).value,
        "shares": shares,
    }


def session_readout(root, session, client):
    close, end, request = request_bounds(session)
    if pd.Timestamp.now(tz="UTC") <= end:
        raise ValueError("The closing record study requires a completed observation window")
    archives = {}
    sources = {}
    for kind in KINDS:
        path = root / ARCHIVE / session.isoformat() / f"{kind}.json"
        sources[kind], archives[kind] = read_pages(path, kind, request, end, client)
    auctions = auction_rows(sources["auctions"], session)
    trades = marked_trades(sources["trades"], close, end)
    symbols = {}
    for symbol in SYMBOLS:
        first, second = auctions.get(symbol, []), trades.get(symbol, [])
        auction = summarize(first, close, end)
        trade = summarize(second, close, end)
        evidence = {"auction_endpoint": auction, "trade_endpoint": trade}
        if auction["status"] == trade["status"] == "observed":
            evidence["agreement"] = {
                "timestamp_matches": auction["event_utc"] == trade["event_utc"],
                "shares_match": auction["shares"] == trade["shares"],
                "price_matches": first[0]["p"] == second[0]["p"],
            }
        symbols[symbol] = evidence
    return {
        "scope": "historical_arca_closing_auction_print_identity_and_share_coverage",
        "session_date_et": session.isoformat(),
        "feed": "sip",
        "scheduled_equity_close_utc": close.isoformat(),
        "window_end_utc": end.isoformat(),
        "original_market_receipt_times": "unobserved",
        "archives": archives,
        "symbols": symbols,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, choices=SESSIONS)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        client = ClosingHistory(Credentials.from_environment()) if args.fetch else None
        selected = (args.session,) if args.session else HISTORICAL_DAYS
        report = {"sessions": {str(day): session_readout(root, day, client) for day in selected}}
        if args.retain:
            name = f"{args.session}.json" if args.session else "historical-report.json"
            publish(checked(root / ARCHIVE / name), report)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
