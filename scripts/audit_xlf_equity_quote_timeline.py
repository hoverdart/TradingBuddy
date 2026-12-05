"""Compare a live IEX basket snapshot with later same-feed quote history."""

import argparse
import base64
import json
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import audit_xlf_basket_quotes as history
import observe_xlf_equity_quotes as live
from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp, usable_quote

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

BOOK_FIELDS = ("bp", "ap", "bs", "as")


def compare_symbol(snapshot, snapshot_status, events, *, start, requested, received):
    evidence = {"snapshot_cutoff_status": snapshot_status}
    if snapshot_status not in {"two_sided", "stale"}:
        return {**evidence, "status": "snapshot_quote_unusable_at_cutoff"}

    snapshot_stamp = timestamp(snapshot)
    newer_events = [stamp for stamp, _ in events if stamp > snapshot_stamp]
    evidence.update(
        {
            "snapshot_event_at_utc": snapshot_stamp.isoformat(),
            "newer_history_events_by_request": sum(stamp <= requested for stamp in newer_events),
            "newer_history_events_after_request_by_response": sum(
                requested < stamp <= received for stamp in newer_events
            ),
            "newer_history_events_after_response": sum(stamp > received for stamp in newer_events),
        }
    )
    if snapshot_stamp < start:
        return {**evidence, "status": "snapshot_older_than_history_window"}

    same_event = [row for stamp, row in events if stamp == snapshot_stamp]
    if not same_event:
        return {**evidence, "status": "snapshot_event_missing_from_history"}
    if not all(map(usable_quote, same_event)):
        return {**evidence, "status": "unusable_historical_book_at_snapshot_event"}

    books = {tuple(row[field] for field in BOOK_FIELDS) for row in same_event}
    if len(books) > 1:
        return {**evidence, "status": "ambiguous_historical_book_at_snapshot_event"}
    snapshot_book = tuple(snapshot[field] for field in BOOK_FIELDS)
    status = "book_match" if snapshot_book in books else "book_differs"
    return {**evidence, "status": status}


def equity_weight_points(positions, snapshot_states):
    weights = Counter()
    for row in positions:
        symbol = row["B"]
        if symbol in snapshot_states and symbol != "XLF":
            weights[snapshot_states[symbol]] += Decimal(row["E"])
    return {state: format(weight, "f") for state, weight in weights.items()}


def event_coverage(rows, received, cutoff):
    start = cutoff - history.LOOKBACK
    recent = [(stamp, row) for stamp, row in rows if start <= stamp <= cutoff]
    early = [(stamp, row) for stamp, row in recent if stamp <= received]
    return {
        "by_snapshot_receipt": history.latest_status(early, start, received)["status"],
        "by_cutoff": history.latest_status(recent, start, cutoff)["status"],
    }


def compare_feed_coverage(positions, snapshot_states, iex_rows, sip_rows, received, cutoff):
    states = {"live_iex_by_cutoff": snapshot_states}
    for feed, rows in (("iex", iex_rows), ("sip", sip_rows)):
        by_symbol = {
            symbol: event_coverage(rows[symbol], received, cutoff) for symbol in snapshot_states
        }
        for label in ("by_snapshot_receipt", "by_cutoff"):
            states[f"historical_{feed}_{label}"] = {
                symbol: result[label] for symbol, result in by_symbol.items()
            }

    groups = defaultdict(list)
    equity_symbols, _ = history.equity_tickers(positions)
    if set(snapshot_states) != {*equity_symbols, "XLF"}:
        raise ValueError("Quote coverage does not match the pinned equity cohort")
    weights = {row["B"]: Decimal(row["E"]) for row in positions if row["B"] in equity_symbols}
    for symbol in equity_symbols:
        qualified_views = tuple(
            view for view, results in states.items() if results[symbol] == "two_sided"
        )
        groups[qualified_views].append(symbol)
    return {
        "fresh_event_at_or_after_utc": (cutoff - history.LOOKBACK).isoformat(),
        "views": {
            view: {
                "equity_status_counts": dict(Counter(results[symbol] for symbol in equity_symbols)),
                "published_equity_weight_points_by_status": equity_weight_points(
                    positions, results
                ),
                "xlf_quote_status": results["XLF"],
            }
            for view, results in states.items()
        },
        "qualification_patterns": [
            {
                "two_sided_views": list(views),
                "symbols": symbols,
                "published_equity_weight_points": format(
                    sum(weights[symbol] for symbol in symbols), "f"
                ),
            }
            for views, symbols in sorted(groups.items())
        ],
    }


def audit(root, session, *, compare_feeds=False, as_of=None):
    available_by = utc(as_of or datetime.now(UTC)) if compare_feeds else None
    day = session.isoformat()
    issuer_root = safe_path(root / history.ISSUER_ARCHIVE / day)
    path = safe_path(root / live.ARCHIVE / day / "capture.json")
    cutoff = live.cutoff_for(session)
    archived = live.replay_capture(path, issuer_root, session, cutoff, available_by=available_by)
    if archived is None:
        raise ValueError("The live basket quote response was not yet received")
    cohort, observation = archived
    requested = datetime.fromisoformat(observation["request_started_at_utc"])
    received = datetime.fromisoformat(observation["response_received_at_utc"])
    if (
        observation["coverage"] is None
        or received > cutoff
        or not observation["holdings_match_preceding_session"]
    ):
        raise ValueError("The live basket response did not qualify for the comparison")

    raw = path.read_bytes()
    if sha256(raw).hexdigest() != observation["quote_receipt_sha256"]:
        raise ValueError("Live basket quote receipt changed during verification")
    body = base64.b64decode(json.loads(raw)["body"], validate=True)
    envelope = json.loads(body, parse_float=Decimal, object_pairs_hook=live.unique_object)
    snapshots = envelope["quotes"]
    holdings_path = safe_path(issuer_root / cohort.attempt / "holdings.json")
    holdings, _, holdings_sha256 = history.read_source(holdings_path, "holdings")
    if holdings_sha256 != cohort.digest:
        raise ValueError("Pinned holdings receipt changed during verification")
    _, positions = history.holdings_table(holdings)
    directory = safe_path(root / history.ARCHIVE / day / cohort.attempt / "minute-context")
    rows, coverage = history.quote_history(
        safe_path(directory / f"{live.FEED}.json"),
        cohort.symbols,
        cutoff,
        live.FEED,
        None,
        lookback=history.MINUTE,
        available_by=available_by,
    )
    start = cutoff - history.MINUTE
    snapshot_states = observation["coverage"]["symbols"]
    results = {}
    for symbol, snapshot_status in snapshot_states.items():
        result = compare_symbol(
            snapshots.get(symbol),
            snapshot_status,
            rows[symbol],
            start=start,
            requested=requested,
            received=received,
        )
        results[symbol] = {**result, "history": coverage["statuses"][symbol]}
    report = {
        "scope": "same_feed_xlf_equity_quote_identity_and_coverage",
        "feed": live.FEED,
        "session_date_et": day,
        "cutoff_at_utc": cutoff.isoformat(),
        "historical_window_start_at_utc": start.isoformat(),
        "historical_original_receipt_times": "unobserved",
        "issuer_holdings_receipt_sha256": cohort.digest,
        "snapshot_receipt_sha256": observation["quote_receipt_sha256"],
        "snapshot_requested_at_utc": requested.isoformat(),
        "snapshot_received_at_utc": received.isoformat(),
        "historical_receipt_sha256": coverage["receipt_sha256"],
        "historical_page_receipts_utc": [t.isoformat() for t in coverage["retrieved_at_utc"]],
        "equity_counts_by_comparison_status": dict(
            Counter(evidence["status"] for symbol, evidence in results.items() if symbol != "XLF")
        ),
        "published_equity_weight_points_by_snapshot_cutoff_status": equity_weight_points(
            positions, snapshot_states
        ),
        "symbols": results,
    }
    if compare_feeds:
        sip_rows, sip_coverage = history.quote_history(
            safe_path(directory / "sip.json"),
            cohort.symbols,
            cutoff,
            "sip",
            None,
            lookback=history.MINUTE,
            available_by=available_by,
        )
        report["feed_coverage"] = {
            "available_at_utc": max(
                coverage["retrieved_at_utc"][-1], sip_coverage["retrieved_at_utc"][-1]
            ).isoformat(),
            "historical_sip_receipt_sha256": sip_coverage["receipt_sha256"],
            "historical_sip_page_receipts_utc": [
                t.isoformat() for t in sip_coverage["retrieved_at_utc"]
            ],
            **compare_feed_coverage(positions, snapshot_states, rows, sip_rows, received, cutoff),
        }
    return report, directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    parser.add_argument("--compare-feed-coverage", action="store_true")
    parser.add_argument("--as-of", type=datetime.fromisoformat)
    args = parser.parse_args()
    if args.as_of is not None and not args.compare_feed_coverage:
        parser.error("--as-of requires --compare-feed-coverage")
    try:
        if args.as_of is not None and utc(args.as_of) > datetime.now(UTC):
            raise ValueError("The comparison requires a current or earlier assessment clock")
        report, directory = audit(
            _check(args.root, collection=True),
            args.session,
            compare_feeds=args.compare_feed_coverage,
            as_of=args.as_of,
        )
        if args.retain:
            name = (
                "feed-coverage-comparison.json"
                if args.compare_feed_coverage
                else "snapshot-comparison.json"
            )
            publish(safe_path(directory / name), report)
    except INCOMPLETE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
