"""Compare XLF's workbook units with dated issuer and exchange references."""

import argparse
import json
import re
import subprocess
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from audit_xlf_basket_quotes import FUTURE
from audit_xlf_basket_sources import ARCHIVE as ISSUER_ARCHIVE
from audit_xlf_basket_sources import INCOMPLETE, holdings_table, read_source, safe_path
from check_forward_coverage import DEFAULT_ROOT

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-basket-non-equity-v1")
CLASS_PDF = "issuer-class-identifiers"
CLASS_URL = (
    "https://www.ssga.com/library-content/products/fund-docs/cash/us/related/"
    "supplemental-document/combined-stt-and-ssga-qii-2026-us-en-cash.pdf"
)
FILING_URL = "https://www.sec.gov/Archives/edgar/data/1064641/000119312526486045/d148413dncsr.htm"
CME_CONTRACT_URL = (
    "https://www.cmegroup.com/trading/equity-index/e-mini-s-and-p-select-sector-futures-faq.html"
)
CME_SYMBOL_URL = "https://www.cmegroup.com/reports/cme-equity-sector-products-report.pdf"
# Transcribed from XLF's September schedule of investments and the CME references.
FILING_DATE = date(2026, 9, 30)
FUTURES_EXPIRY = date(2026, 12, 18)
FILING_CONTRACTS = 455
MULTIPLIER = 250
MONEY_MARKET_ID = "924QSGII3"


def class_g_ids(page_text):
    header = re.findall(r"\bAs of (\d{1,2} [A-Za-z]+ \d{4})\b", page_text)
    lines = re.findall(
        r"^\s*State Street Institutional U\.S\. Government Money Market Fund\s*-\s*G Class"
        r"[ \t]+\d+[ \t]+([A-Z]{5})[ \t]+([A-Z0-9]{9})\b",
        page_text,
        re.MULTILINE,
    )
    if len(header) != 1 or len(lines) != 1:
        raise ValueError("The issuer file must identify one dated government fund Class G row")
    ticker, cusip = lines[0]
    return {"document_as_of": header[0], "ticker": ticker, "cusip": cusip}


def class_g_source(directory):
    pdf = safe_path(directory / f"{CLASS_PDF}.pdf").read_bytes()
    receipt = safe_path(directory / f"{CLASS_PDF}.json").read_bytes()
    metadata = json.loads(receipt)
    if (
        metadata["source_url"] != CLASS_URL
        or metadata["sha256"] != sha256(pdf).hexdigest()
        or metadata["bytes"] != len(pdf)
    ):
        raise ValueError("State Street class PDF provenance disagrees")
    text = subprocess.run(
        ["pdftotext", "-f", "1", "-l", "1", "-layout", "-", "-"],
        input=pdf,
        capture_output=True,
        check=True,
    ).stdout.decode()
    return {
        **class_g_ids(text),
        "source_url": CLASS_URL,
        "pdf_sha256": metadata["sha256"],
        "retrieved_at_utc": metadata["retrieved_at_utc"],
    }


def compare_units(effective, records, class_reference):
    (future,) = (
        row for row in records if (row["B"], row["C"], " ".join(row["A"].split())) == FUTURE
    )
    (money_market,) = (row for row in records if row["C"] == MONEY_MARKET_ID)
    quantity = Decimal(future["G"])
    if quantity <= 0:
        raise ValueError("Unexpected December XAF issuer quantity")
    return {
        "holdings_as_of": effective,
        "futures": {
            "issuer_ticker": future["B"],
            "issuer_identifier": future["C"],
            "issuer_quantity": quantity,
            "issuer_weight_sign": int(Decimal(future["E"]).compare(0)),
            "cme_contract": "XAFZ6",
            "expiration": FUTURES_EXPIRY,
            "usd_per_index_point_per_contract": MULTIPLIER,
            "reference_position_date": FILING_DATE,
            "reference_contracts": FILING_CONTRACTS,
            "reference_side": "long",
            "quantity_matches_reference_contracts_times_multiplier": (
                quantity == FILING_CONTRACTS * MULTIPLIER
            ),
            "reference_position_matches_holdings_date": effective == FILING_DATE,
            "filing_url": FILING_URL,
            "cme_contract_url": CME_CONTRACT_URL,
            "cme_symbol_url": CME_SYMBOL_URL,
        },
        "money_market": {
            "issuer_name": money_market["A"],
            "issuer_identifier": money_market["C"],
            "public_class_g_reference": class_reference,
            "public_identifier_matches_workbook": money_market["C"] == class_reference["cusip"],
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issuer-session", type=date.fromisoformat, required=True)
    parser.add_argument("--issuer-attempt", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or not re.fullmatch(r"\d{8}T\d{12}Z", args.issuer_attempt):
            raise ValueError("Unexpected private archive root or issuer attempt name")
        snapshot = (
            root / ISSUER_ARCHIVE / str(args.issuer_session) / args.issuer_attempt / "holdings.json"
        )
        raw, received, digest = read_source(safe_path(snapshot), "holdings")
        effective, holdings = holdings_table(raw)
        archive = safe_path(root / ARCHIVE)
        result = {
            "scope": "non_equity_source_units_only",
            "holdings_retrieved_at_utc": received,
            "holdings_receipt_sha256": digest,
            **compare_units(effective, holdings, class_g_source(archive)),
        }
        destination = safe_path(archive / f"{args.issuer_attempt}-units.json")
        publish(destination, result)
    except (*INCOMPLETE, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(result, default=str, sort_keys=True))
    print(f"Non-equity units receipt: {destination}")


if __name__ == "__main__":
    main()
