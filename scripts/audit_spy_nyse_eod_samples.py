"""Check the public 2019 NYSE ETF report samples against the retained SPY SIP data."""

import argparse
import csv
import json
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from io import StringIO
from pathlib import Path
from xml.etree import ElementTree

from audit_sector_close_auctions import ARCA, CLOSING_TRADE, arca_close
from audit_spy_official_close_coverage import ARCHIVE as SIP_ARCHIVE
from audit_spy_official_close_coverage import (
    INPUT_AUDIT_SHA256,
    bound_auctions,
    bound_daily_bars,
)
from check_sector_data_pilot import positive
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

DIRECTORY = "https://ftp.nyse.com/Reference%20Data%20Samples/NYSE%20ARCA%20EOD%20ETF%20REPORT/"
DATES = ("2019-10-07", "2019-10-08")
ARCHIVE = Path("data/quarantine/spy-nyse-eod-samples-v1")
IDENTITY = {
    "Symbol": "SPY",
    "CUSIP": "78462F103",
    "ETP ISIN": "US78462F1030",
    "Primary Exchange": ARCA,
    "Currency": "USD",
}
PRICES = ("Primary Exchange Close Price", "Consolidated Close Price")


def select_rows(rows, symbols):
    found = {}
    for row in rows:
        symbol = row.get("Symbol")
        if symbol not in symbols:
            continue
        if symbol in found or None in row or None in row.values():
            raise ValueError(f"Incomplete or duplicate NYSE report row for {symbol}")
        found[symbol] = row
    if found.keys() != set(symbols):
        raise ValueError("NYSE report is missing a requested symbol")
    return found


def text_rows(body, symbols):
    # The historical text export contains single-byte characters in issuer names.
    text = body.removeprefix(b"\xef\xbb\xbf").decode("latin-1")
    reader = csv.DictReader(StringIO(text), delimiter="|")
    fields = reader.fieldnames or []
    if not {"Trade Date", *IDENTITY, *PRICES}.issubset(fields) or len(fields) != len(set(fields)):
        raise ValueError("Unexpected NYSE ETF report columns")
    return select_rows(reader, symbols)


def xml_rows(body, symbols):
    root = ElementTree.fromstring(body)
    if root.tag != "ArcaEODIndexReport":
        raise ValueError("Unexpected NYSE ETF XML report")
    matches = []
    for element in root.findall("IssueSymbol"):
        if element.findtext("Symbol") not in symbols:
            continue
        row = {field.tag.replace("_", " "): field.text or "" for field in element}
        if len(row) != len(element):
            raise ValueError("Duplicate NYSE XML fields for a requested symbol")
        matches.append(row)
    return select_rows(matches, symbols)


def price_fields(row, day, *, identity=IDENTITY, fields=PRICES):
    if row.get("Trade Date") != day.replace("-", "") or any(
        row.get(field) != value for field, value in identity.items()
    ):
        raise ValueError("NYSE sample date or instrument identity disagrees")
    prices = {field: Decimal(row[field]) for field in fields}
    if not all(positive(price) for price in prices.values()):
        raise ValueError("NYSE close fields must have positive prices")
    return prices


def read_sample(archive, day, extension, fetch):
    name = f"IDX_US_NYSE_ARCA_REF_ETF_EOD_{day.replace('-', '')}.{extension}"
    url = DIRECTORY + name
    path = checked_path(archive / f"{name}.http.json")
    existing = path.is_file()
    if not existing and not fetch:
        raise ValueError(f"Missing NYSE sample {name}. Use --fetch to archive it.")
    record = json.loads(path.read_bytes()) if existing else request(url)
    body, received = verify_response(record, url, now_utc())
    if body is None or record["http_status"] != 200 or record["error"] is not None:
        raise ValueError(f"NYSE sample {name} returned HTTP {record['http_status']}")
    if not existing:
        publish(path, record)
    return body, {
        "filename": name,
        "body_sha256": record["body_sha256"],
        "receipt_sha256": sha256(path),
        "received_at_utc": received.isoformat(),
        "http_last_modified": record["headers"].get("Last-Modified"),
    }


def audit(root, *, fetch=False):
    root = _check(root, collection=True)
    archive = checked_path(root / ARCHIVE)
    calendar, daily, raw_hash = bound_daily_bars(root)
    close_by_date = {str(day.date()): close for day, close in calendar.close.items()}
    auctions, auction_evidence = bound_auctions(checked_path(root / SIP_ARCHIVE), close_by_date)
    sessions = {}
    for day in DATES:
        text, text_receipt = read_sample(archive, day, "txt", fetch)
        xml, xml_receipt = read_sample(archive, day, "xml", fetch)
        prices = price_fields(text_rows(text, ("SPY",))["SPY"], day)
        if prices != price_fields(xml_rows(xml, ("SPY",))["SPY"], day):
            raise ValueError(f"NYSE sample text and XML close prices disagree on {day}")
        primary = Fraction(prices["Primary Exchange Close Price"])
        status, _, closing_trade = arca_close(auctions[day], close_by_date[day])
        sessions[day] = {
            "sample_receipts": [text_receipt, xml_receipt],
            "nyse_primary_and_consolidated_close_match": len(set(prices.values())) == 1,
            "arca_closing_trade_status": status,
            "nyse_primary_matches_arca_closing_trade": primary == closing_trade
            if closing_trade is not None
            else None,
            "nyse_primary_matches_sip_raw_daily_bar": primary == daily[day],
            "sip_closing_trade_venues_matching_raw_daily_bar": sorted(
                {
                    row["x"]
                    for row in auctions[day]
                    if row["c"] == CLOSING_TRADE
                    and positive(row.get("p"))
                    and Fraction(str(row["p"])) == daily[day]
                }
            ),
        }
    return {
        "scope": "public_nyse_eod_spy_close_sample_comparison",
        "original_publication_times": "unknown",
        "source_hashes": {
            "input_audit": INPUT_AUDIT_SHA256,
            "raw_daily_bars": raw_hash,
            "sip_auction_archive": auction_evidence["archive_sha256"],
        },
        "date_coverage": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true", help="Archive the public NYSE sample files")
    args = parser.parse_args()
    try:
        report = audit(args.root, fetch=args.fetch)
        path = checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json")
        publish(path, report)
    except (
        ElementTree.ParseError,
        InvalidOperation,
        KeyError,
        OSError,
        TypeError,
        ValueError,
    ) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
