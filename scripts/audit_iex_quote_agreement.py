"""Compare quote-input coverage under full-book and price-only agreement."""

import argparse
import json
from collections import Counter
from datetime import date
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from opening_quote_clock import boundary_coverage
from probe_alpaca_stream import (
    FEED,
    MINUTE,
    MODEL_MINUTES,
    RESEARCH_MINUTES,
    SYMBOLS,
    opening_archive,
)
from verify_alpaca_stream import parse_utc, read_attempt, safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("IEX quote evidence path contains a symlink")
    return path


def compare_cutoffs(full_book, price_only):
    counts = {symbol: Counter() for symbol in SYMBOLS}
    for full, prices in zip(full_book, price_only, strict=True):
        if full["boundary_utc"] != prices["boundary_utc"]:
            raise ValueError("Quote policies must use the same boundaries")
        for symbol in SYMBOLS:
            old, new = full["symbols"][symbol]["status"], prices["symbols"][symbol]["status"]
            if old != new:
                counts[symbol][f"{old}_to_{new}"] += 1
    return {
        "boundaries": len(full_book),
        "full_book": boundary_coverage(full_book),
        "price_only": boundary_coverage(price_only),
        "changed_symbol_boundaries": {symbol: dict(counts[symbol]) for symbol in SYMBOLS},
    }


def receipt_audit(attempt):
    manifest = json.loads(safe_read(attempt / "manifest.json"))
    session = date.fromisoformat(manifest["session_date_et"])
    opened = parse_utc(manifest["first_minute_utc"])
    last = parse_utc(manifest["last_minute_utc"])
    deadline = parse_utc(manifest["deadline_utc"])
    (market,) = schedule(session.isoformat(), session.isoformat()).itertuples()
    if (
        not market.open <= opened <= last < last + MINUTE <= market.close
        or (last - opened) % MINUTE
    ):
        raise ValueError("Expected a regular-session minute grid")
    minutes = (last - opened) // MINUTE + 1
    retained_raw = safe_read(attempt / "verification.json")
    retained = json.loads(retained_raw)
    if retained.get("scope") == "regular_session_transport_preflight":
        retained = retained["verification"]
    result, _ = read_attempt(
        attempt, session, opened, deadline, minutes=minutes, compare_price_agreement=True
    )
    quotes = result.get("quote_observations", {})
    if quotes.get("status") != "verified":
        raise ValueError("Quote agreement requires continuously verified IEX receipts")
    price_cutoffs = quotes.pop("price_only_cutoffs")
    if result != retained:
        raise ValueError("Retained IEX verification disagrees with quote replay")
    full_cutoffs = quotes["cutoffs"]
    report = {
        "scope": "iex_quote_agreement_input_coverage",
        "clock": "original_receipt",
        "session_date_et": session.isoformat(),
        "verification_sha256": sha256(retained_raw).hexdigest(),
        "quote_frames_sha256": quotes["frames_sha256"],
        "coverage": compare_cutoffs(full_cutoffs, price_cutoffs),
    }
    if minutes == RESEARCH_MINUTES and opened == market.open:
        report["after_opening_range"] = compare_cutoffs(
            full_cutoffs[MODEL_MINUTES:], price_cutoffs[MODEL_MINUTES:]
        )
    return report


def historical_audit(root):
    import audit_iex_gap_session_quote_grid as gap_grid

    archive = checked(root / gap_grid.ARCHIVE)
    raw = safe_read(archive / "opening-gap-quote-boundaries.json")
    audited = gap_grid.audit(archive, None, compare_price_agreement=True)
    summaries = {}
    for day, session in audited["sessions"].items():
        rows = (session["symbols"][symbol]["cutoffs"] for symbol in SYMBOLS)
        full, prices = [], []
        for group in zip(*rows, strict=True):
            boundary = group[0]["boundary_utc"]
            if any(row["boundary_utc"] != boundary for row in group):
                raise ValueError("Historical quote symbols have different boundaries")
            full_symbols, price_symbols = {}, {}
            for symbol, row in zip(SYMBOLS, group, strict=True):
                full_symbols[symbol] = row["latest_quote"]
                price_symbols[symbol] = row.pop("price_only_latest_quote")
            full.append({"boundary_utc": boundary, "symbols": full_symbols})
            prices.append({"boundary_utc": boundary, "symbols": price_symbols})
        summaries[day] = compare_cutoffs(full, prices)
    if audited != json.loads(raw):
        raise ValueError("Retained historical IEX quote grid disagrees with replay")
    return {
        "scope": "iex_quote_agreement_input_coverage",
        "clock": "historical_event_only",
        "historical_quote_grid_sha256": sha256(raw).hexdigest(),
        "sessions": summaries,
    }, archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat)
    mode.add_argument("--attempt", type=Path)
    mode.add_argument("--bar-gap", action="store_true")
    parser.add_argument("--minutes", type=int, choices=(MODEL_MINUTES, RESEARCH_MINUTES))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    if args.minutes is not None and args.session is None:
        parser.error("--minutes requires --session")
    try:
        root = _check(args.root, collection=True)
        if args.bar_gap:
            report, archive = historical_audit(root)
            target = archive / "opening-gap-quote-agreement.json"
        else:
            if args.attempt is not None:
                attempt = _check(args.attempt, collection=True)
            else:
                parent = checked(opening_archive(root, args.session, args.minutes or MODEL_MINUTES))
                attempts = sorted(parent.glob(f"{FEED}-*"))
                if len(attempts) != 1:
                    raise ValueError("Expected a single IEX opening capture")
                (attempt,) = attempts
            report = receipt_audit(checked(attempt))
            target = attempt / "quote-agreement.json"
        if args.retain:
            publish(checked(target), report)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
