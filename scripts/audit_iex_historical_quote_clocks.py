"""Compare native IEX TOPS clocks and sizes with retained Alpaca IEX history."""

import argparse
import json
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from statistics import median

import audit_iex_native_tops as tops
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from compare_iex_opening_quotes import history_rows
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

START = pd.Timestamp(f"{tops.SESSION_DATE}T13:30:00Z")
END = START + pd.Timedelta(seconds=11)
HISTORICAL_ROUND_LOT_SHARES = 100


def ordered_positions(source, requested):
    remaining = iter(enumerate(source))
    positions = []
    for price_pair in requested:
        match = next((index for index, terms in remaining if terms == price_pair), None)
        if match is None:
            return None
        positions.append(match)
    return positions


def compare_quotes(native, alpaca):
    alpaca_times = {event.value for event, _ in alpaca}
    result = {
        "native_quotes": len(native),
        "alpaca_quotes": len(alpaca),
        "exact_event_time_matches": len(alpaca_times & {quote.event_ns for quote in native}),
        "exact_transport_send_time_matches": len(
            alpaca_times & {quote.sent_ns for quote in native}
        ),
        "exact_vendor_capture_time_matches": len(
            alpaca_times & {quote.captured_ns for quote in native}
        ),
    }
    native_prices = [
        (Decimal(quote.bid_price).scaleb(-4), Decimal(quote.ask_price).scaleb(-4))
        for quote in native
    ]
    alpaca_prices = [(row["bp"], row["ap"]) for _, row in alpaca]
    earliest = ordered_positions(native_prices, alpaca_prices)
    latest_reversed = ordered_positions(native_prices[::-1], alpaca_prices[::-1])
    if not alpaca_prices or earliest is None or latest_reversed is None:
        return {**result, "ordered_price_alignment": "unverified"}
    latest = [len(native) - 1 - index for index in reversed(latest_reversed)]
    aligned = [
        (native[first], event, row)
        for first, last, (event, row) in zip(earliest, latest, alpaca, strict=True)
        if first == last
    ]
    result.update(
        ordered_price_alignment="unique" if len(aligned) == len(alpaca) else "ambiguous",
        uniquely_aligned_quotes=len(aligned),
        ambiguous_price_positions=len(alpaca) - len(aligned),
        aligned_sizes_equal_floored_100_share_lots=sum(
            (
                quote.bid_shares // HISTORICAL_ROUND_LOT_SHARES,
                quote.ask_shares // HISTORICAL_ROUND_LOT_SHARES,
            )
            == (row["bs"], row["as"])
            for quote, _, row in aligned
        ),
        aligned_native_quotes_with_partial_round_lot=sum(
            bool(
                quote.bid_shares % HISTORICAL_ROUND_LOT_SHARES
                or quote.ask_shares % HISTORICAL_ROUND_LOT_SHARES
            )
            for quote, _, _ in aligned
        ),
    )
    if aligned:
        result["median_alpaca_event_minus_native_clocks_ns"] = {
            "native_event": median(event.value - quote.event_ns for quote, event, _ in aligned),
            "native_transport_send": median(
                event.value - quote.sent_ns for quote, event, _ in aligned
            ),
            "vendor_packet_capture": median(
                event.value - quote.captured_ns for quote, event, _ in aligned
            ),
        }
    return result


def audit(root, client):
    native_report, native_quotes = tops.read_sample(root, fetch=False)
    results = {}
    for symbol in tops.SYMBOLS:
        quotes = native_quotes[symbol]
        if (
            not quotes
            or quotes[-1].event_ns < END.value
            or native_report["symbols"][symbol]["event_clock_decreases"]
        ):
            raise ValueError(f"IEX native quote order or extent disagrees for {symbol}")
        selected = [quote for quote in quotes if START.value <= quote.event_ns < END.value]
        path = checked_path(
            root / tops.ARCHIVE / f"{tops.SESSION_DATE}-alpaca-iex-{symbol}-11s.json"
        )
        rows, proof = history_rows(path, symbol, START, END, END, client, feed="iex")
        if any(
            not START <= event < END or (row["bx"], row["ax"], row["z"]) != ("V", "V", "B")
            for event, row in rows
        ) or any(right <= left for (left, _), (right, _) in pairwise(rows)):
            raise ValueError(f"Unexpected Alpaca IEX quote clocks or venues for {symbol}")
        results[symbol] = {**compare_quotes(selected, rows), "alpaca_history": proof}
    return {
        "scope": "historical_iex_native_and_alpaca_ordered_quote_comparison",
        "session_date_et": tops.SESSION_DATE,
        "start_utc": START.isoformat(),
        "end_utc": END.isoformat(),
        "native_receipt_sha256": native_report["receipt_sha256"],
        "historical_round_lot_shares": HISTORICAL_ROUND_LOT_SHARES,
        "alpaca_original_local_receipts": "unobserved",
        "symbols": results,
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
            path = checked_path(
                root / tops.ARCHIVE / f"{tops.SESSION_DATE}-quote-clock-comparison.json"
            )
            publish(path, report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
