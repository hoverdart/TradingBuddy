"""Observe the primary-exchange closing prices displayed by the sector funds' issuer."""

import argparse
import base64
import gzip
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from time import sleep
from uuid import uuid4

import requests
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from observe_sector_distributions import EASTERN, SPY_SYMBOLS, capture_paths, parse_time
from probe_sector_quote_clock import checked_path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import collection_window, schedule
from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/sector-official-close-observations-v1")
SPY_ARCHIVE = Path("data/quarantine/spy-official-close-observations-v1")
START, END = "2026-12-04", "2027-01-06"
SPY_END = "2027-02-01"
WINDOWS = ("manual", "before-open", "after-close")
TRANSIENT_HTTP = {408, 500, 502, 503, 504}
TRANSIENT_TRANSPORT = {"ConnectTimeout", "ConnectionError", "ReadTimeout", "Timeout"}
RESPONSE_HEADERS = (
    "age",
    "cache-control",
    "cache-status",
    "date",
    "etag",
    "last-modified",
    "x-cache",
)
SECTORS = {
    "XLB": "materials",
    "XLC": "communication-services",
    "XLE": "energy",
    "XLF": "financial",
    "XLI": "industrial",
    "XLK": "technology",
    "XLP": "consumer-staples",
    "XLRE": "real-estate",
    "XLU": "utilities",
    "XLV": "health-care",
    "XLY": "consumer-discretionary",
}
USD = re.compile(r"\$(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)\.[0-9]{2}")


def fund_url(symbol):
    if symbol == "SPY":
        return "https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy"
    return (
        "https://www.ssga.com/us/en/individual/etfs/"
        f"state-street-{SECTORS[symbol]}-select-sector-spdr-etf-{symbol.lower()}"
    )


def first_text(element):
    return next(element.stripped_strings, "")


def official_close(body, symbol):
    page = BeautifulSoup(body, "html.parser")
    titles = page.select('meta[property="og:title"]')
    if len(titles) != 1 or not titles[0].get("content", "").startswith(f"{symbol}:"):
        raise ValueError("Wrong issuer fund identity")
    headings = [h for h in page.select("section h2") if first_text(h) == "Fund Market Price"]
    if len(headings) != 1:
        raise ValueError("Missing or ambiguous fund market price section")
    heading = headings[0]
    labels = heading.select("span.date")
    if len(labels) != 1 or not (label := first_text(labels[0])).startswith("as of "):
        raise ValueError("Missing or ambiguous fund market price date")
    day = datetime.strptime(label.removeprefix("as of "), "%b %d %Y").date().isoformat()
    rows = [
        th
        for th in heading.find_parent("section").select("th")
        if first_text(th) == "Closing Price"
    ]
    if len(rows) != 1:
        raise ValueError("Missing or ambiguous issuer Closing Price row")
    description = " ".join(rows[0].get_text(" ", strip=True).lower().split())
    if "official closing price" not in description or "primary listing exchange" not in description:
        raise ValueError("Unverified meaning of issuer Closing Price")
    prices = rows[0].find_parent("tr").select("td")
    value = first_text(prices[0]) if len(prices) == 1 else ""
    if not USD.fullmatch(value) or (price := Decimal(value[1:].replace(",", ""))) <= 0:
        raise ValueError("Unusable issuer close price")
    return day, str(price)


def fetch_page(client, symbol):
    url = fund_url(symbol)
    status, error, body = None, None, b""
    headers = {}
    started = datetime.now(UTC)
    try:
        response = client.get(url, timeout=(5, 12), allow_redirects=False)
        received = datetime.now(UTC)
        status, body = response.status_code, response.content
        headers = {
            name: response.headers[name] for name in RESPONSE_HEADERS if name in response.headers
        }
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    return {
        "url": url,
        "requested_at_utc": started.isoformat(),
        "observed_at_utc": received.isoformat(),
        "status_code": status,
        "transport_error": error,
        "response_headers": headers,
        "sha256": hashlib.sha256(body).hexdigest(),
        "body_gzip": base64.b64encode(gzip.compress(body, mtime=0)).decode("ascii"),
    }


def observed_close(record, symbol):
    if record["url"] != fund_url(symbol):
        raise ValueError("Unexpected issuer page URL")
    received = parse_time(record["observed_at_utc"])
    if received < parse_time(record["requested_at_utc"]):
        raise ValueError("Backward clock in issuer response")
    body = gzip.decompress(base64.b64decode(record["body_gzip"], validate=True))
    if hashlib.sha256(body).hexdigest() != record["sha256"]:
        raise ValueError("Changed issuer response")
    if record["status_code"] != 200 or record["transport_error"] is not None:
        raise ValueError(f"Issuer response {record['transport_error'] or record['status_code']}")
    day, price = official_close(body, symbol)
    calendar = schedule(day, day)
    if calendar.empty or calendar.close.iloc[0] > received:
        raise ValueError("Issuer close label does not identify a completed session")
    return day, price


def in_window(now, window, *, end=END):
    if window == "manual":
        return True
    day = now.astimezone(EASTERN).date().isoformat()
    if not START <= day <= end:
        return False
    calendar = schedule(day, day)
    if calendar.empty:
        return False
    if window == "before-open":
        return now < calendar.open.iloc[0]
    return now >= calendar.close.iloc[0]


def capture_batch(archive, window, symbols, now, day, target):
    folder = checked_path(archive / day / f"{now:%H%M%S%fZ}-{window}-{uuid4().hex}")
    folder.mkdir(mode=0o700, parents=True)
    results, retryable = {}, []
    with requests.Session() as client:
        for symbol in symbols:
            record = fetch_page(client, symbol)
            write_json(folder / f"{symbol}.json", record)
            try:
                observed_day, _ = observed_close(record, symbol)
                results[symbol] = {
                    "observed_session_et": observed_day,
                    "target_seen": observed_day == target,
                }
            except (EOFError, KeyError, OSError, TypeError, ValueError) as error:
                results[symbol] = {"error": str(error)}
                if (
                    record["transport_error"] in TRANSIENT_TRANSPORT
                    or record["status_code"] in TRANSIENT_HTTP
                ):
                    retryable.append(symbol)
    return results, retryable


def capture(archive, window, *, symbols=SECTORS, end=END):
    now = datetime.now(UTC)
    day = now.astimezone(EASTERN).date().isoformat()
    if not in_window(now, window, end=end):
        return {"status": "outside_scheduled_window", "capture_date_et": day, "window": window}
    target = collection_window(now, months=0)[1]
    results, retryable = capture_batch(archive, window, symbols, now, day, target)
    retried = {}
    if retryable:
        sleep(5)
        now = datetime.now(UTC)
        if now.astimezone(EASTERN).date().isoformat() == day and in_window(now, window, end=end):
            retried, _ = capture_batch(archive, window, retryable, now, day, target)
            results.update(retried)
    return {
        "status": "incomplete" if any("error" in item for item in results.values()) else "captured",
        "capture_date_et": day,
        "window": window,
        "target_session_et": target,
        "target_prices_seen": sum(item.get("target_seen", False) for item in results.values()),
        "retried_symbols": list(retried),
        "recovered_symbols": [symbol for symbol, item in retried.items() if "error" not in item],
        "symbols": results,
    }


def audit(archive, as_of, *, symbols=SECTORS, include_receipt_hashes=False):
    cutoff = utc(as_of)
    observations, failed = [], Counter()
    for path in capture_paths(archive):
        raw = checked_path(path).read_bytes()
        record = json.loads(raw)
        seen = parse_time(record["observed_at_utc"])
        if seen > cutoff:
            continue
        if (
            path.stem not in symbols
            or path.parents[1].name
            != parse_time(record["requested_at_utc"]).astimezone(EASTERN).date().isoformat()
        ):
            raise ValueError("Unexpected issuer observation partition")
        try:
            day, price = observed_close(record, path.stem)
        except (EOFError, KeyError, OSError, TypeError, ValueError):
            failed[path.stem] += 1
            continue
        receipt_hash = hashlib.sha256(raw).hexdigest() if include_receipt_hashes else None
        observations.append((seen, day, path.stem, price, record["sha256"], receipt_hash))

    prices, receipts = {}, {}
    for seen, day, symbol, price, digest, receipt_hash in sorted(observations):
        version = {"available_at_utc": seen.isoformat(), "price": price, "source_sha256": digest}
        if include_receipt_hashes:
            version["source_receipt_sha256"] = receipt_hash
            by_time = receipts.setdefault(symbol, {})
            summary = {**version, "session_date_et": day}
            if by_time.setdefault(seen.isoformat(), summary) != summary:
                raise ValueError("Conflicting issuer responses share an indistinguishable time")
        versions = prices.setdefault(day, {}).setdefault(symbol, [])
        if versions and price == versions[-1]["price"]:
            continue
        if versions and seen == parse_time(versions[-1]["available_at_utc"]):
            raise ValueError("Conflicting closes share an indistinguishable receipt time")
        versions.append(version)
    report = {
        "as_of_utc": cutoff.isoformat(),
        "successful_observations": len(observations),
        "failed_observations": dict(failed),
        "funds_seen_by_session_et": {day: len(funds) for day, funds in sorted(prices.items())},
        "versions": prices,
    }
    if include_receipt_hashes:
        report["successful_receipts"] = receipts
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--cohort", choices=("sector", "spy"), default="sector")
    parser.add_argument("--window", choices=WINDOWS)
    parser.add_argument("--as-of", type=parse_time)
    args = parser.parse_args()
    if (args.mode == "audit" and args.window) or (args.mode == "capture" and args.as_of):
        parser.error("--window applies to capture and --as-of applies to audit")
    try:
        relative, symbols, end = (
            (SPY_ARCHIVE, SPY_SYMBOLS, SPY_END) if args.cohort == "spy" else (ARCHIVE, SECTORS, END)
        )
        archive = checked_path(_check(args.root, collection=True) / relative)
        if args.mode == "capture":
            result = capture(archive, args.window or "manual", symbols=symbols, end=end)
        else:
            result = audit(archive, args.as_of or datetime.now(UTC), symbols=symbols)
        print(json.dumps(result, indent=2))
        return 1 if result.get("status") == "incomplete" else 0
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
