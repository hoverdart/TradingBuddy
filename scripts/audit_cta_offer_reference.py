"""Check exact-message round-lot and odd-lot offer references in Daily TAQ samples."""

import argparse
import csv
import json
from collections import Counter
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

from audit_odd_lot_quote_fields import (
    ARCHIVE,
    NYSE_PREFIX_BYTES,
    NYSE_SESSION,
    capture_gzip_prefix,
    nyse_rows,
    verified_gzip_prefix,
    verified_nyse_prefix,
)
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.cta_odd_lots import publication_batches, publication_time
from tradingbuddy.research.registration import publish

DIRECTORY = (
    "https://ftp.nyse.com/Reference%20Data%20Samples/Daily_TAQ_Quotes_with_OL_BOLO/20260501/"
)
CONTROL = "A"  # First symbol in the public A quote file and the NBBO file.
SAMPLES = {
    "bbo-a": ("SPLITS_US_ALL_BBO/SPLITS_US_ALL_BBO_A_20260501.gz", 2_513_512_456),
    "bbo-s": ("SPLITS_US_ALL_BBO/SPLITS_US_ALL_BBO_S_20260501.gz", 4_273_817_558),
    "bbo-x": ("SPLITS_US_ALL_BBO/SPLITS_US_ALL_BBO_X_20260501.gz", 1_363_397_702),
    "nbbo": ("EQY_US_ALL_NBBO/EQY_US_ALL_NBBO_20260501.gz", 8_356_250_040),
}
QUOTE_FIELDS = {
    "Symbol",
    "Time",
    "Sequence_Number",
    "Source_Of_Quote",
    "National_BBO_Ind",
    "Exchange",
    "Offer_Price",
    "Offer_Size",
}
NATIONAL_OFFER_FIELDS = {"Best_Offer_Price", "Best_Offer_Size", "Best_Offer_Exchange"}


def message_key(row):
    return row["Symbol"], row["Time"], int(row["Sequence_Number"])


def read_quotes(lines, *, national=False):
    reader = csv.DictReader(lines, delimiter="|")
    required = QUOTE_FIELDS | (NATIONAL_OFFER_FIELDS if national else set())
    if not required.issubset(reader.fieldnames or ()):
        raise ValueError("Unexpected Daily TAQ round-lot fields")
    rows = list(reader)
    if not rows or any(None in row or None in row.values() for row in rows):
        raise ValueError("Incomplete Daily TAQ round-lot records")
    keys = [message_key(row) for row in rows]
    if any(right <= left for left, right in pairwise(keys)):
        raise ValueError("Daily TAQ round-lot messages are duplicated or out of order")
    return rows


def read_sample(root, sample, *, fetch):
    relative, total = SAMPLES[sample]
    url = DIRECTORY + relative
    path = checked_path(root / ARCHIVE / f"2026-05-01-nyse-{sample}-prefix.http.json")
    if fetch and not path.is_file():
        capture_gzip_prefix(path, url, total, prefix_bytes=NYSE_PREFIX_BYTES)
    raw = path.read_bytes()
    record = json.loads(raw)
    lines, received = verified_gzip_prefix(record, url, total, prefix_bytes=NYSE_PREFIX_BYTES)
    rows = read_quotes(lines, national=sample == "nbbo")
    last = rows[-1]
    return rows, {
        "url": url,
        "archive_available_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "complete_rows_in_prefix": len(rows),
        "first_symbol": rows[0]["Symbol"],
        "last_symbol": last["Symbol"],
        "last_publication_utc": publication_time(NYSE_SESSION, last["Time"]).isoformat(),
    }


def covered_symbol_rows(rows, symbol):
    # The byte boundary may cut an equal-time group even when its last row is complete.
    trailing = (rows[-1]["Symbol"], rows[-1]["Time"])
    return {
        (publication_time(NYSE_SESSION, row["Time"]), int(row["Sequence_Number"])): row
        for row in rows
        if row["Symbol"] == symbol and (symbol, row["Time"]) < trailing
    }


def exact_national_offer(quote, national):
    if quote["Source_Of_Quote"] != "C" or national["Source_Of_Quote"] != "C":
        raise ValueError("Expected exact-message CTA round-lot quotes")
    same_message = ("Exchange", "National_BBO_Ind")
    side_fields = ("Offer_Price", "Offer_Size")
    if any(quote[name] != national[name] for name in same_message) or any(
        Decimal(quote[name] or "0") != Decimal(national[name] or "0") for name in side_fields
    ):
        raise ValueError("CTA quote and NBBO disagree about the same message")
    if national["National_BBO_Ind"] == "O":
        if Decimal(national["Best_Offer_Price"] or "0") != 0:
            raise ValueError("A cleared national best offer has a price")
        return None
    price = Decimal(national["Best_Offer_Price"])
    size = Decimal(national["Best_Offer_Size"])
    if not price.is_finite() or price <= 0 or not size.is_finite() or size < 0:
        raise ValueError("Invalid explicit national best offer")
    if national["National_BBO_Ind"] == "G" and (
        Decimal(quote["Offer_Price"]) != price
        or Decimal(quote["Offer_Size"]) != size
        or quote["Exchange"] != national["Best_Offer_Exchange"]
    ):
        raise ValueError("CTA indicator G disagrees with the national offer fields")
    return price


def compare_offers(odd_lots, round_lots, nbbo, symbol):
    batches = list(publication_batches(odd_lots, NYSE_SESSION))
    if not batches:
        raise ValueError("Expected a nonempty CTA odd-lot prefix")
    round_lot_by_key = covered_symbol_rows(round_lots, symbol)
    national_by_key = covered_symbol_rows(nbbo, symbol)
    covered = [batch for batch in batches[:-1] if symbol in batch.changes]
    counts = Counter()
    differences = []
    for batch in covered:
        for update in batch.updates:
            if update.symbol != symbol:
                continue
            key = (batch.published_at, update.sequence)
            actual = round_lot_by_key.get(key)
            national = national_by_key.get(key)
            if actual is None or national is None:
                counts["round_lot_or_nbbo_message_missing"] += 1
                continue
            nbo = exact_national_offer(actual, national)
            offer = update.book.offer
            if nbo is None or offer is None or offer.price is None or not offer.size:
                counts["matched_message_without_both_offers"] += 1
                continue
            counts["matched_message_with_both_offers"] += 1
            cents = format(((nbo - offer.price) * 100).normalize(), "f")
            differences.append(
                {
                    "published_at_utc": batch.published_at.isoformat(),
                    "sequence": update.sequence,
                    "national_minus_odd_lot_offer_cents": cents,
                }
            )
    return {
        "symbol": symbol,
        "odd_lot_publication_groups": len(covered),
        "counts": dict(counts),
        "offer_differences": differences,
    }


def audit(root, *, fetch):
    acquisitions = {}
    quotes = {}
    for sample in SAMPLES:
        quotes[sample], acquisitions[sample] = read_sample(root, sample, fetch=fetch)
    bolo_path = checked_path(root / ARCHIVE / "2026-05-01-nyse-cqs-1-prefix.http.json")
    raw = bolo_path.read_bytes()
    lines, received = verified_nyse_prefix(json.loads(raw))
    return {
        "scope": "cta_public_sample_exact_message_offer_reference",
        "session_date_et": str(NYSE_SESSION),
        "original_quote_receipt_times": "unobserved",
        "odd_lot_receipt_sha256": sha256(raw).hexdigest(),
        "odd_lot_archive_available_at_utc": received.isoformat(),
        "round_lot_and_nbbo_acquisitions": acquisitions,
        "control": compare_offers(list(nyse_rows(lines)), quotes["bbo-a"], quotes["nbbo"], CONTROL),
        "research_symbol_coverage": {
            symbol: {
                "round_lot_rows_observed": sum(row["Symbol"] == symbol for row in quotes[sample]),
                "nbbo_rows_observed": sum(row["Symbol"] == symbol for row in quotes["nbbo"]),
            }
            for symbol, sample in (("SPY", "bbo-s"), ("XLF", "bbo-x"))
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private quote archive")
        report = audit(root, fetch=args.fetch)
        if args.retain:
            publish(checked_path(root / ARCHIVE / "2026-05-01-exact-cta-offers.json"), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
