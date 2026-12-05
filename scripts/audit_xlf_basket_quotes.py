"""Check XLF member quote coverage before a fixed historical cutoff, without valuation."""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from audit_xlf_basket_sources import ARCHIVE as ISSUER_ARCHIVE
from audit_xlf_basket_sources import INCOMPLETE, holdings_table, read_source, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import (
    archived_response_bytes,
    decode_archived_pages,
    market_rows,
    usable_quote,
)

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-basket-quote-coverage-v1")
LOOKBACK = timedelta(seconds=5)
MINUTE = timedelta(minutes=1)
FEEDS = ("sip", "iex")
FUTURE = ("IXAZ6", "ADI394XV5", "XAF FINANCIAL DEC26")


def equity_tickers(records):
    symbols = set()
    exclusions = []
    for row in records:
        symbol, identifier, name = row["B"], row["C"], " ".join(row["A"].split())
        if symbol == "-" or (symbol, identifier, name) == FUTURE:
            exclusions.append({"name": name, "currency": row["H"], "ticker": symbol})
            continue
        if (
            symbol == "XLF"
            or symbol in symbols
            or row["H"] != "USD"
            or not re.fullmatch(r"[A-Z][A-Z0-9.]*", symbol)
            or Decimal(row["E"]) <= 0
            or Decimal(row["G"]) <= 0
        ):
            raise ValueError(f"Unresolved equity identity for {symbol} in the holdings file")
        symbols.add(symbol)
    if not symbols:
        raise ValueError("No equity quote requests from the holdings file")
    return tuple(sorted(symbols)), exclusions


def latest_status(rows, start, cutoff):
    previous = start
    for stamp, _ in rows:
        if not previous <= stamp <= cutoff:
            raise ValueError("Quote times are outside the requested window or order")
        previous = stamp
    if not rows:
        return {"status": "no_update", "events": 0}
    stamp, last = rows[-1]
    if any(row != last for time, row in rows if time == stamp):
        status = "ambiguous"
    elif usable_quote(last):
        status = "two_sided"
    else:
        status = "unusable"
    return {
        "status": status,
        "events": len(rows),
        "latest_event_at_utc": stamp.isoformat(),
    }


def quote_history(path, symbols, cutoff, feed, client, *, lookback=LOOKBACK, available_by=None):
    start = cutoff - lookback
    parameters = {
        "symbols": ",".join(symbols),
        "feed": feed,
        "start": start.isoformat(),
        "end": cutoff.isoformat(),
        "limit": 10000,
        "sort": "asc",
        "asof": "-",
    }
    evidence = archived_response_bytes(path, "quotes", parameters, client)
    capture = json.loads(evidence)
    receipts = [utc(datetime.fromisoformat(page["retrieved_at_utc"])) for page in capture["pages"]]
    if not receipts or receipts != sorted(receipts) or receipts[0] <= cutoff:
        raise ValueError("Historical quote receipts must follow the cutoff in page order")
    if available_by is not None and receipts[-1] > utc(available_by):
        raise ValueError(f"Historical {feed.upper()} quote archive not yet received")
    payloads = list(
        decode_archived_pages(capture, path.name, "quotes", parameters, parse_float=Decimal)
    )
    rows = market_rows(payloads, "quotes", symbols=symbols)
    for page in payloads:
        batch = page["quotes"] or {}
        if "next_page_token" not in page or sum(map(len, batch.values())) > parameters["limit"]:
            raise ValueError("Unexpected pagination metadata in the stock quote response")

    statuses = {symbol: latest_status(rows[symbol], start, cutoff) for symbol in symbols}
    counts = Counter(status["status"] for symbol, status in statuses.items() if symbol != "XLF")
    return rows, {
        "page_count": len(payloads),
        "receipt_sha256": sha256(evidence).hexdigest(),
        "retrieved_at_utc": receipts,
        "equity_status_counts": dict(counts),
        "statuses": statuses,
    }


def quote_coverage(path, symbols, cutoff, feed, client, *, lookback=LOOKBACK):
    _, coverage = quote_history(path, symbols, cutoff, feed, client, lookback=lookback)
    return coverage


def audit_quotes(directory, issuer_path, session, client=None, *, lookback=LOOKBACK):
    raw, received, digest = read_source(issuer_path, "holdings")
    effective, records = holdings_table(raw)
    calendar = schedule(str(session - timedelta(days=14)), str(session))
    if len(calendar) < 2 or calendar.index[-1].date() != session:
        raise ValueError("The requested date must be an exchange session")
    if calendar.index[-2].date() != effective:
        raise ValueError("Coverage requires holdings dated to the preceding exchange session")
    cutoff = calendar.open.iloc[-1].to_pydatetime() + timedelta(minutes=30)
    symbols, exclusions = equity_tickers(records)
    requested = tuple(sorted((*symbols, "XLF")))
    feeds = {
        feed: quote_coverage(
            safe_path(directory / f"{feed}.json"),
            requested,
            cutoff,
            feed,
            client,
            lookback=lookback,
        )
        for feed in FEEDS
    }
    return {
        "scope": "historical_equity_quote_coverage_only",
        "session_date_et": session,
        "window_start_utc": cutoff - lookback,
        "cutoff_utc": cutoff,
        "quote_clock": "vendor_event_time",
        "original_quote_receipt_times": "unobserved",
        "holdings_date_et": effective,
        "holdings_retrieved_at_utc": received,
        "holdings_receipt_by_cutoff": received <= cutoff,
        "holdings_receipt_sha256": digest,
        "equity_requests": len(symbols),
        "unpriced_holdings": exclusions,
        "feeds": feeds,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--issuer-session", type=date.fromisoformat, required=True)
    parser.add_argument("--issuer-attempt", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing quote responses")
    parser.add_argument(
        "--minute-context", action="store_true", help="Archive the prior full minute separately"
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or not re.fullmatch(r"\d{8}T\d{12}Z", args.issuer_attempt):
            raise ValueError("Unexpected private archive root or issuer attempt name")
        holdings = (
            root / ISSUER_ARCHIVE / str(args.issuer_session) / args.issuer_attempt / "holdings.json"
        )
        directory = root / ARCHIVE / str(args.session) / args.issuer_attempt
        if args.minute_context:
            directory /= "minute-context"
        directory = safe_path(directory)
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        lookback = MINUTE if args.minute_context else LOOKBACK
        result = audit_quotes(
            directory, safe_path(holdings), args.session, client, lookback=lookback
        )
        publish(safe_path(directory / "report.json"), result)
    except (*INCOMPLETE, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, default=str, sort_keys=True))
    print(f"Basket quote coverage receipt: {directory / 'report.json'}")


if __name__ == "__main__":
    main()
