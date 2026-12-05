"""Audit dated open-interest coverage for the expiration study."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import requests
from audit_expiration_close_auctions import HISTORICAL_DAYS, read_pages
from audit_expiration_close_quotes import SYMBOLS, checked, session_windows
from audit_expiration_option_series import OBSERVATIONS, PREFLIGHT, study_bounds
from check_forward_coverage import DEFAULT_ROOT
from observe_expiration_close_quotes import DEFAULT_PAIR, PAIRS, SESSIONS
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, Page
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

URL = "https://paper-api.alpaca.markets/v2/options/contracts"
ARCHIVE = Path("data/quarantine/expiration-open-interest-v1")
KIND = "option_contracts"


def contract_request(symbol, expiry, status):
    return {
        "underlying_symbols": symbol,
        "root_symbol": symbol,
        "expiration_date": str(expiry),
        "status": status,
        "limit": 1000,
    }


class OptionCatalog:
    def __init__(self, credentials):
        self.headers = {
            "APCA-API-KEY-ID": credentials.key,
            "APCA-API-SECRET-KEY": credentials.secret,
            "Accept-Encoding": "identity",
        }

    def pages(self, kind, parameters):
        if kind != KIND or parameters not in (
            contract_request(symbol, expiry, status)
            for symbol in SYMBOLS
            for status, expiries in (("inactive", HISTORICAL_DAYS), ("active", SESSIONS))
            for expiry in expiries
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


def coverage(pages, symbol, expiry, prior_session, *, status):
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
                or row["status"] != status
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


def preceding_session(day):
    before = schedule(str(day - timedelta(days=7)), str(day - timedelta(days=1)))
    return before.index[-1].date()


def audit(root, client):
    sessions = {}
    for expiry in HISTORICAL_DAYS:
        _, close = session_windows(expiry)["final_regular_minute"]
        prior = preceding_session(expiry)
        observed = {}
        for symbol in SYMBOLS:
            path = root / ARCHIVE / str(expiry) / f"{symbol}.json"
            request = contract_request(symbol, expiry, "inactive")
            pages, source = read_pages(path, KIND, request, close, client)
            observed[symbol] = {
                **coverage(pages, symbol, expiry, prior, status="inactive"),
                "archive": source,
            }
        sessions[str(expiry)] = {"preceding_exchange_session": str(prior), "symbols": observed}
    return {"sessions": sessions, "original_publication_or_receipt_times": "unobserved"}


def prospective_symbol(path, symbol, expiry, prior, start, cutoff, client):
    checked(path)
    if not path.exists():
        if client is None:
            return {"status": "missing_receipt"}
        if not start <= now_utc() < cutoff:
            raise ValueError("Option catalog collection is outside the observation window")
    request = contract_request(symbol, expiry, "active")
    pages, source = read_pages(path, KIND, request, start - timedelta(microseconds=1), client)
    available = stamp(source["page_receipts_utc"][-1])
    if available >= cutoff:
        return {"status": "unavailable_at_cutoff"}
    return {
        "status": "observed",
        "available_at_utc": available.isoformat(),
        **coverage(pages, symbol, expiry, prior, status="active"),
        "archive": source,
    }


def prospective(folder, observation, client):
    start, cutoff = study_bounds(observation)
    prior = preceding_session(observation)
    expiries = PAIRS[DEFAULT_PAIR] if observation == PREFLIGHT else (observation,)
    return {
        "observation_session_et": str(observation),
        "preceding_exchange_session": str(prior),
        "reference_window_start_utc": cutoff.isoformat(),
        "expirations": {
            str(expiry): {
                symbol: prospective_symbol(
                    folder / str(expiry) / f"{symbol}.json",
                    symbol,
                    expiry,
                    prior,
                    start,
                    cutoff,
                    client,
                )
                for symbol in SYMBOLS
            }
            for expiry in expiries
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--observation", type=date.fromisoformat, choices=OBSERVATIONS)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        client = OptionCatalog(Credentials.from_environment()) if args.fetch else None
        if args.observation is None:
            report = audit(root, client)
            path = root / ARCHIVE / "historical-report.json"
            complete = True
        else:
            folder = checked(root / ARCHIVE / "prospective" / str(args.observation))
            report = prospective(folder, args.observation, client)
            path = folder / "report.json"
            complete = all(
                result["status"] == "observed"
                for results in report["expirations"].values()
                for result in results.values()
            )
        if args.retain and complete:
            publish(checked(path), report)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    if args.fetch and not complete:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
