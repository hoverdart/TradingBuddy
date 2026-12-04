"""Audit dated open-interest coverage for the four historical expiration study Fridays."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import requests
from audit_expiration_close_auctions import HISTORICAL_DAYS, read_pages
from audit_expiration_close_quotes import SYMBOLS, checked, session_windows
from check_forward_coverage import DEFAULT_ROOT

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, Page
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

URL = "https://paper-api.alpaca.markets/v2/options/contracts"
ARCHIVE = Path("data/quarantine/expiration-open-interest-v1")
KIND = "option_contracts"


def contract_request(symbol, expiry):
    return {
        "underlying_symbols": symbol,
        "root_symbol": symbol,
        "expiration_date": str(expiry),
        "status": "inactive",
        "limit": 1000,
    }


class ExpiredContracts:
    def __init__(self, credentials):
        self.headers = {
            "APCA-API-KEY-ID": credentials.key,
            "APCA-API-SECRET-KEY": credentials.secret,
            "Accept-Encoding": "identity",
        }

    def pages(self, kind, parameters):
        if kind != KIND or parameters not in (
            contract_request(symbol, expiry) for symbol in SYMBOLS for expiry in HISTORICAL_DAYS
        ):
            raise ValueError("Option catalog requests must use a fixed study expiry and root")
        query, seen = parameters, set()
        with requests.Session() as session:
            while True:
                try:
                    response = session.get(
                        URL,
                        params=query,
                        headers=self.headers,
                        allow_redirects=False,
                        timeout=(5, 15),
                    )
                except requests.RequestException as error:
                    raise ValueError(
                        f"Option catalog retrieval failed ({type(error).__name__})"
                    ) from None
                retrieved = datetime.now(UTC).isoformat()
                if response.status_code != 200:
                    raise ValueError(f"Option catalog returned HTTP {response.status_code}")
                payload = response.json()
                yield Page(response.content, payload, query, retrieved)
                token = payload["next_page_token"]
                if token is None or token == "":
                    break
                if not isinstance(token, str) or token in seen:
                    raise ValueError("Invalid option catalog pagination token")
                seen.add(token)
                query = {**parameters, "page_token": token}


def open_interest_status(row, prior_session):
    count, reported = row.get("open_interest"), row.get("open_interest_date")
    if count is not None and (not isinstance(count, str) or not count.isdecimal()):
        raise ValueError("Invalid option catalog open-interest count")
    if reported is None:
        return "no_value_or_date" if count is None else "value_without_date"
    reported = date.fromisoformat(reported)
    if count is None:
        return "date_without_value"
    if reported == prior_session:
        return "previous_session_value"
    return "dated_earlier_value" if reported < prior_session else "dated_later_value"


def coverage(pages, symbol, expiry, prior_session):
    statuses, source_dates, sides = Counter(), Counter(), Counter()
    identities = set()
    for payload in pages:
        rows = payload[KIND]
        if not isinstance(rows, list):
            raise ValueError("Expected a list of option contracts")
        for row in rows:
            designation, side = row["symbol"], row["type"]
            if (
                row["expiration_date"] != str(expiry)
                or row["underlying_symbol"] != symbol
                or row["root_symbol"] != symbol
                or row["status"] != "inactive"
                or side not in {"call", "put"}
                or not isinstance(designation, str)
                or not designation
                or designation in identities
            ):
                raise ValueError("Unexpected or duplicate option catalog identity")
            identities.add(designation)
            sides[side] += 1
            statuses[open_interest_status(row, prior_session)] += 1
            if row.get("open_interest_date") is not None:
                source_dates[row["open_interest_date"]] += 1
    return {
        "series": len(identities),
        "sides": dict(sides),
        "open_interest_coverage": dict(statuses),
        "source_dates": dict(source_dates),
    }


def audit(root, client):
    sessions = {}
    for expiry in HISTORICAL_DAYS:
        _, close = session_windows(expiry)["final_regular_minute"]
        before = schedule(str(expiry - timedelta(days=7)), str(expiry - timedelta(days=1)))
        prior = before.index[-1].date()
        observed = {}
        for symbol in SYMBOLS:
            path = root / ARCHIVE / str(expiry) / f"{symbol}.json"
            pages, source = read_pages(path, KIND, contract_request(symbol, expiry), close, client)
            observed[symbol] = {**coverage(pages, symbol, expiry, prior), "archive": source}
        sessions[str(expiry)] = {"preceding_exchange_session": str(prior), "symbols": observed}
    return {"sessions": sessions, "original_publication_or_receipt_times": "unobserved"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        client = ExpiredContracts(Credentials.from_environment()) if args.fetch else None
        report = audit(root, client)
        if args.retain:
            publish(checked(root / ARCHIVE / "historical-report.json"), report)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
