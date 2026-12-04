"""Compare a live IEX basket snapshot with later same-feed quote history."""

import argparse
import base64
import json
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import audit_xlf_basket_quotes as history
import observe_xlf_equity_quotes as live
from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp, usable_quote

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


def audit(root, session):
    day = session.isoformat()
    issuer_root = safe_path(root / history.ISSUER_ARCHIVE / day)
    path = safe_path(root / live.ARCHIVE / day / "capture.json")
    cutoff = live.cutoff_for(session)
    cohort, observation = live.replay_capture(path, issuer_root, session, cutoff)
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
    return report, directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        report, directory = audit(_check(args.root, collection=True), args.session)
        if args.retain:
            publish(safe_path(directory / "snapshot-comparison.json"), report)
    except INCOMPLETE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
