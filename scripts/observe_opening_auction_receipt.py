"""Archive bounded SIP opening-auction requests around real and delayed cutoffs."""

import argparse
import base64
import json
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
import requests
from check_forward_coverage import DEFAULT_ROOT
from probe_delayed_sip_trades import SYMBOLS, opening_time
from verify_alpaca_stream import parse_utc, safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials, Page
from tradingbuddy.research.alpaca_trade_window import trade_amounts, utc_timestamp
from tradingbuddy.research.registration import publish

URL = "https://data.alpaca.markets/v2/stocks/auctions"
ARCHIVE = Path("data/quarantine/alpaca-opening-auction-receipts")
POLLS = {
    "before_decision": (timedelta(minutes=1, seconds=40), timedelta(minutes=2)),
    "after_first_minute_delay": (
        timedelta(minutes=16, seconds=5),
        timedelta(minutes=16, seconds=50),
    ),
    "after_delayed_cutoff": (timedelta(minutes=17, seconds=10), timedelta(minutes=17, seconds=45)),
}
START_TOLERANCE = timedelta(seconds=5)
LAUNCH_LEAD = timedelta(seconds=45)
FIRST_DELAYED_POLL_LAUNCH_LEAD = timedelta(seconds=75)


def receipt_window(opened, poll):
    target, cutoff = POLLS[poll]
    return opened + target, opened + cutoff


def launch_window(opened, poll):
    target, _ = receipt_window(opened, poll)
    lead = FIRST_DELAYED_POLL_LAUNCH_LEAD if poll == "after_first_minute_delay" else LAUNCH_LEAD
    return target - lead, target + START_TOLERANCE


def auction_request(opened, *, symbols=SYMBOLS):
    end = utc_timestamp(opened) + pd.Timedelta(minutes=1, nanoseconds=-1)
    return {
        "symbols": ",".join(symbols),
        "feed": "sip",
        "sort": "asc",
        "asof": "-",
        "limit": 10000,
        "start": opened.isoformat(),
        "end": end.isoformat(),
    }


def fetch(opened, credentials, *, symbols=SYMBOLS):
    return fetch_auction_pages(auction_request(opened, symbols=symbols), credentials)


def fetch_auction_pages(base, credentials):
    headers = {
        "APCA-API-KEY-ID": credentials.key,
        "APCA-API-SECRET-KEY": credentials.secret,
        "Accept-Encoding": "identity",
    }
    pages, seen = [], set()
    params = base
    try:
        with requests.Session() as client:
            while True:
                response = client.get(
                    URL, params=params, headers=headers, allow_redirects=False, timeout=(4, 8)
                )
                received = datetime.now(UTC)
                pages.append(
                    {
                        "request": params,
                        "received_at_utc": received.isoformat(),
                        "http_status": response.status_code,
                        "body": base64.b64encode(response.content).decode("ascii"),
                        "sha256": sha256(response.content).hexdigest(),
                    }
                )
                if response.status_code != 200:
                    return pages, "http_error"
                token = response.json()["next_page_token"]
                if token is None or token == "":
                    return pages, None
                if not isinstance(token, str) or token in seen:
                    return pages, "invalid_pagination"
                seen.add(token)
                params = {**base, "page_token": token}
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        return pages, type(error).__name__


def historical_auction_pages(parameters, credentials):
    pages, error = fetch_auction_pages(parameters, credentials)
    if error is not None:
        status = pages[-1]["http_status"] if pages else None
        raise ValueError(f"SIP auction history failed ({error}, HTTP status {status})")
    for page in pages:
        body = base64.b64decode(page["body"], validate=True)
        if page["http_status"] != 200 or sha256(body).hexdigest() != page["sha256"]:
            raise ValueError("SIP auction response status or checksum disagrees")
        yield Page(body, json.loads(body), page["request"], page["received_at_utc"])


def verify(receipt, *, include_trade_terms=False):
    session = date.fromisoformat(receipt["session_date_et"])
    opened = opening_time(session)
    target, cutoff = receipt_window(opened, receipt["poll"])
    started = parse_utc(receipt["started_at_utc"])
    if receipt["endpoint"] != URL or not target <= started <= target + START_TOLERANCE:
        raise ValueError("Auction request was outside the scheduled receipt window")
    base = auction_request(opened)
    request, seen = base, set()
    prior = started
    marks = {symbol: [] for symbol in SYMBOLS}
    pages = receipt["pages"]
    for index, page in enumerate(pages):
        terminal_error = index == len(pages) - 1 and receipt["error"] is not None
        body = base64.b64decode(page["body"], validate=True)
        received = parse_utc(page["received_at_utc"])
        if (
            page["request"] != request
            or sha256(body).hexdigest() != page["sha256"]
            or received < prior
        ):
            raise ValueError("Auction page request, checksum, or receipt chronology disagrees")
        prior = received
        if page["http_status"] != 200:
            if terminal_error and receipt["error"] == "http_error":
                break
            raise ValueError("Auction receipt contains an unexpected refused page")
        try:
            data = json.loads(body, parse_float=Decimal)
            token = data["next_page_token"]
        except (KeyError, TypeError, ValueError):
            if terminal_error:
                break
            raise
        batch = data["auctions"] or {}
        if not isinstance(batch, dict) or set(batch) - set(SYMBOLS):
            raise ValueError("Unexpected symbols in auction response")
        for symbol, days in batch.items():
            for day in days:
                if day["d"] != session.isoformat():
                    raise ValueError("Auction response included a different New York session")
                for row in day["o"] or []:
                    if (row["x"], row["c"]) == ("P", "O"):
                        event = utc_timestamp(row["t"])
                        price, shares = trade_amounts(row)
                        if (
                            not opened <= event < opened + timedelta(minutes=1)
                            or event > received
                            or shares <= 0
                        ):
                            raise ValueError(
                                "Arca opening trade has invalid timestamp, price or size"
                            )
                        marks[symbol].append(
                            {
                                "venue": row["x"],
                                "event_at_utc": event.isoformat(),
                                "price": str(price),
                                "shares": shares,
                            }
                        )
        if token is None or token == "":
            request = None
        elif not isinstance(token, str) or token in seen:
            if terminal_error and receipt["error"] == "invalid_pagination":
                break
            raise ValueError("Invalid or repeated auction continuation token")
        else:
            seen.add(token)
            request = {**base, "page_token": token}

    complete = receipt["error"] is None
    if complete and (not pages or request is not None):
        raise ValueError("Auction receipt lacks its terminal page")
    on_time = complete and prior <= cutoff
    return {
        "session_date_et": session.isoformat(),
        "poll": receipt["poll"],
        "started_at_utc": started.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "available_at_utc": prior.isoformat() if pages else None,
        "http_statuses": [page["http_status"] for page in pages],
        "error": receipt["error"],
        "complete_response_by_cutoff": on_time,
        "symbols": {
            symbol: {
                "opening_trade_event_times_utc": [mark["event_at_utc"] for mark in terms],
                "unique_opening_trade_available_by_cutoff": on_time and len(terms) == 1,
                **(
                    {"opening_trade_terms": terms if on_time else []} if include_trade_terms else {}
                ),
            }
            for symbol, terms in marks.items()
        },
    }


def observe(session, root, credentials):
    opened = opening_time(session)
    now = datetime.now(UTC)
    selected = [
        name
        for name in POLLS
        for earliest, latest in (launch_window(opened, name),)
        if earliest <= now <= latest
    ]
    if len(selected) != 1:
        raise ValueError("No scheduled auction observation is due")
    name = selected[0]
    target, _ = receipt_window(opened, name)
    archive = root / ARCHIVE / session.isoformat()
    output = archive / f"{name}.json"
    if not root.is_dir() or _check(output, collection=True) != output:
        raise ValueError("Invalid opening-auction archive path")
    if output.exists():
        return verify(json.loads(safe_read(output)))
    time.sleep(max(0.0, (target - datetime.now(UTC)).total_seconds()))
    started = datetime.now(UTC)
    if not target <= started <= target + START_TOLERANCE:
        raise ValueError("Missed the scheduled auction request start")
    pages, error = fetch(opened, credentials)
    receipt = {
        "endpoint": URL,
        "session_date_et": session.isoformat(),
        "poll": name,
        "started_at_utc": started.isoformat(),
        "pages": pages,
        "error": error,
    }
    publish(output, receipt)
    return verify(receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--verify", type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        if args.verify is not None:
            report = verify(json.loads(safe_read(_check(args.verify, collection=True))))
        else:
            report = observe(
                args.session, _check(args.root, collection=True), Credentials.from_environment()
            )
        print(json.dumps(report, sort_keys=True))
    except (KeyError, OSError, MissingCredentials, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
