"""Reconcile the eleven-sector cohort against the two public 2019 NYSE EOD reports."""

import argparse
import json
from decimal import InvalidOperation
from pathlib import Path
from xml.etree import ElementTree

import audit_sector_close_auctions as sip
import audit_spy_nyse_eod_samples as nyse

from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-nyse-eod-samples-v1")
SIP_REPORT_HASH = "ce4bfced7658a4a4c00e27155d06dcd19979942ac29b080f2d92b87a25fdeda4"
NYSE_REPORT_HASH = "d0fcb14813180d41df433558e6c0d522a38deaf896268d315b439c32fad52396"
PRICE_FIELDS = (
    *nyse.PRICES,
    "Consolidated Bid Ask Midpoint",
    "Primary Exchange 4PM Bid Ask Midpoint",
)


def bound_report(path, expected_hash):
    path = sip.checked_path(path)
    if sha256(path) != expected_hash:
        raise ValueError(f"Changed source report in {path.parent.name}")
    return json.loads(path.read_bytes())


def sector_nyse_prices(text, xml, day, identities):
    text_rows = nyse.text_rows(text, sip.SYMBOLS)
    xml_rows = nyse.xml_rows(xml, sip.SYMBOLS)
    prices = {}
    for symbol, row in text_rows.items():
        cusip, isin = row["CUSIP"], row["ETP ISIN"]
        if len(cusip) != 9 or len(isin) != 12 or isin[2:-1] != cusip:
            raise ValueError(f"Invalid NYSE identifiers for {symbol}")
        identity = {
            "Symbol": symbol,
            "Primary Exchange": sip.ARCA,
            "Currency": "USD",
            "CUSIP": cusip,
            "ETP ISIN": isin,
        }
        if identities.setdefault(symbol, identity) != identity:
            raise ValueError(f"Changed NYSE identifiers for {symbol}")
        selected = nyse.price_fields(row, day, identity=identity, fields=PRICE_FIELDS)
        paired = nyse.price_fields(xml_rows[symbol], day, identity=identity, fields=PRICE_FIELDS)
        if selected != paired:
            raise ValueError(f"NYSE text and XML prices disagree for {symbol} on {day}")
        prices[symbol] = selected
    return prices


def bound_sector_sip(root):
    sip_report = bound_report(root / sip.ARCHIVE / "coverage.json", SIP_REPORT_HASH)
    sip_sources = sip_report["source_hashes"]
    raw = sip.checked_path(root / sip.DAILY_ARCHIVE / "raw.json")
    auction = sip.checked_path(root / sip.ARCHIVE / "auctions.json")
    if sha256(raw) != sip_sources["daily_raw"] or sha256(auction) != sip_sources["auction"]:
        raise ValueError("Changed sector SIP inputs")

    calendar = sip.schedule(sip.START, sip.END)
    dates = {sip.day_label(day): str(day.date()) for day in calendar.index}
    closes = {str(day.date()): close for day, close in calendar.close.items()}
    _, kind, request = next(sip.source_requests())
    raw_rows = sip.market_rows(sip.archived_pages(raw, kind, request, None), kind)
    raw_prices = {symbol: sip.daily_evidence(raw_rows[symbol], dates)[1] for symbol in sip.SYMBOLS}
    auction_rows = sip.closing_rows(
        sip.archived_pages(auction, "auctions", sip.auction_request(), None), closes
    )
    return closes, raw_prices, auction_rows, sip_sources


def audit(root):
    root = _check(root, collection=True)
    nyse_archive = sip.checked_path(root / nyse.ARCHIVE)
    nyse_report = bound_report(nyse_archive / "coverage.json", NYSE_REPORT_HASH)
    closes, raw_prices, auction_rows, sip_sources = bound_sector_sip(root)

    result, identities = {}, {}
    for day in nyse.DATES:
        text, text_receipt = nyse.read_sample(nyse_archive, day, "txt", fetch=False)
        xml, xml_receipt = nyse.read_sample(nyse_archive, day, "xml", fetch=False)
        if nyse_report["date_coverage"][day]["sample_receipts"] != [text_receipt, xml_receipt]:
            raise ValueError(f"Changed NYSE source receipts for {day}")
        result[day] = {}
        for symbol, prices in sector_nyse_prices(text, xml, day, identities).items():
            primary, consolidated, consolidated_mid, primary_mid = (
                prices[field] for field in PRICE_FIELDS
            )
            status, _, trade = sip.arca_close(auction_rows[symbol].get(day, []), closes[day])
            daily = raw_prices[symbol].get(day)
            result[day][symbol] = {
                "nyse_primary_and_consolidated_close_match": primary == consolidated,
                "arca_closing_trade_status": status,
                "nyse_primary_matches_arca_closing_trade": primary == trade
                if trade is not None
                else None,
                "nyse_primary_matches_raw_sip_daily_bar": primary == daily
                if daily is not None
                else None,
                "raw_sip_daily_bar_matches_nyse_consolidated_midpoint": daily == consolidated_mid
                if daily is not None
                else None,
                "raw_sip_daily_bar_matches_nyse_primary_midpoint": daily == primary_mid
                if daily is not None
                else None,
            }
    return {
        "scope": "sector_public_nyse_eod_close_sample_comparison",
        "original_publication_times": "unknown",
        "source_hashes": {
            "nyse_sample_report": NYSE_REPORT_HASH,
            "sip_sector_report": SIP_REPORT_HASH,
            **sip_sources,
        },
        "date_coverage": result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        report = audit(args.root)
        path = sip.checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json")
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
