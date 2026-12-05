"""Cross-check historical Alpaca SIP quote clocks against dated CTA offer samples."""

import argparse
import json
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_cta_offer_reference import covered_symbol_rows, exact_national_offer, read_sample
from audit_odd_lot_quote_fields import ARCHIVE, NYSE_SESSION, nyse_rows, verified_nyse_prefix
from check_forward_coverage import DEFAULT_ROOT
from compare_iex_opening_quotes import history_rows
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.cta_odd_lots import publication_batches
from tradingbuddy.research.registration import publish

START = pd.Timestamp("2026-05-01T08:00:00Z")
END = START + pd.Timedelta(seconds=6)
SAMPLES = {"A": (1, "A"), "SPY": (20, "B"), "XLF": (24, "B")}


def historical_quote_states(rows, expected_tape):
    by_time = defaultdict(set)
    for event, quote in rows:
        if not START <= event < END or quote["z"] != expected_tape:
            raise ValueError("Unexpected Alpaca SIP event time or tape")
        by_time[event].add(
            tuple(Decimal(quote[name]) for name in ("bp", "ap", "bs", "as"))
            + (quote["bx"], quote["ax"])
        )
    return by_time


def native_quote_state(round_lot, national):
    if exact_national_offer(round_lot, national) is None:
        return None
    return (
        Decimal(national["Best_Bid_Price"]),
        Decimal(national["Best_Offer_Price"]),
        Decimal(national["Best_Bid_Size"]),
        Decimal(national["Best_Offer_Size"]),
        national["Best_Bid_Exchange"],
        national["Best_Offer_Exchange"],
    )


def compare_quote_clock(batches, quotes, symbol, *, native=None):
    counts = Counter()
    differences = []
    for batch in batches:
        if symbol not in batch.changes or not START <= batch.published_at < END:
            continue
        counts["cta_publications_in_window"] += 1
        available = quotes.get(batch.published_at)
        if not available:
            continue
        counts["exact_clock_matches"] += 1
        if len(available) != 1:
            counts["conflicting_alpaca_quotes"] += 1
            continue
        updates = [update for update in batch.updates if update.symbol == symbol]
        if len(updates) != 1:
            counts["ambiguous_cta_message_sequence"] += 1
            continue
        (update,) = updates
        (quote,) = available
        if native is not None:
            key = (batch.published_at, update.sequence)
            round_lot, national = native
            if key not in round_lot or key not in national:
                counts["exact_native_message_missing"] += 1
                continue
            if native_quote_state(round_lot[key], national[key]) != quote:
                counts["native_national_quote_terms_differ"] += 1
                continue
            counts["native_national_quote_terms_match"] += 1
        bid, ask, bid_size, ask_size, _, _ = quote
        if not all(value.is_finite() and value > 0 for value in (bid, ask, bid_size, ask_size)) or (
            bid >= ask
        ):
            counts["alpaca_quote_unusable"] += 1
            continue
        counts["unique_two_sided_clock_matches"] += 1
        offer = update.book.offer
        if offer is None or offer.price is None or not offer.size:
            continue
        counts["matches_with_positive_odd_lot_offer_size"] += 1
        differences.append(
            {
                "published_at_utc": batch.published_at.isoformat(),
                "cta_sequence": update.sequence,
                "alpaca_offer_minus_odd_lot_offer_cents": format(
                    ((ask - offer.price) * 100).normalize(), "f"
                ),
            }
        )
    return {"counts": dict(counts), "historical_offer_differences": differences}


def read_bolo(root, channel):
    path = checked_path(root / ARCHIVE / f"2026-05-01-nyse-cqs-{channel}-prefix.http.json")
    raw = path.read_bytes()
    lines, received = verified_nyse_prefix(json.loads(raw), channel=channel)
    batches = list(publication_batches(nyse_rows(lines), NYSE_SESSION))
    if len(batches) < 2 or batches[-1].published_at < END:
        raise ValueError("CTA prefix does not bound the entire selected clock window")
    return batches[:-1], {
        "receipt_sha256": sha256(raw).hexdigest(),
        "received_at_utc": received.isoformat(),
    }


def audit(root, client=None):
    bbo, bbo_evidence = read_sample(root, "bbo-a", fetch=False)
    nbbo, nbbo_evidence = read_sample(root, "nbbo", fetch=False)
    native = (covered_symbol_rows(bbo, "A"), covered_symbol_rows(nbbo, "A"))
    evidence = {}
    for symbol, (channel, tape) in SAMPLES.items():
        path = checked_path(root / ARCHIVE / f"2026-05-01-alpaca-sip-{symbol}-040000-6s.json")
        rows, proof = history_rows(path, symbol, START, END, END, client, feed="sip")
        batches, bolo = read_bolo(root, channel)
        result = compare_quote_clock(
            batches,
            historical_quote_states(rows, tape),
            symbol,
            native=native if symbol == "A" else None,
        )
        if symbol == "A" and (
            not result["counts"].get("native_national_quote_terms_match")
            or result["counts"].get("native_national_quote_terms_differ")
        ):
            raise ValueError("Alpaca control must agree with explicit CTA national quote terms")
        evidence[symbol] = {
            "cta_odd_lot": bolo,
            "alpaca_sip": {**proof, "quote_records": len(rows)},
            **result,
        }
    return {
        "scope": "historical_cta_and_alpaca_quote_clock_comparison",
        "session_date_et": str(NYSE_SESSION),
        "publication_window_start_utc": START.isoformat(),
        "publication_window_end_utc": END.isoformat(),
        "original_quote_receipt_times": "unobserved",
        "native_control_sources": {"round_lot": bbo_evidence, "nbbo": nbbo_evidence},
        "symbols": evidence,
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
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(root, client)
        if args.retain:
            publish(checked_path(root / ARCHIVE / "2026-05-01-alpaca-cta-quote-clock.json"), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
