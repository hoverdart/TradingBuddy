"""Compare fixed 10:00 Eastern IEX snapshots with surrounding quote history."""

import argparse
import json
import sys
from datetime import UTC, datetime
from functools import partial
from itertools import pairwise
from pathlib import Path

import employment_entry_stream as stream
import observe_employment_entry_quotes as entry
import pandas as pd
from audit_employment_cutoffs import UNREADABLE, regular_iex, snapshot
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from compare_iex_opening_quotes import history_rows
from opening_quote_clock import MINUTE, checkpoint_cadence
from public_http_receipt import stamp
from quote_record_identity import quote_key
from quote_second_spreads import spread_sampling
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-entry-iex-context-v1")


def historical_rows(root, session, symbol, mark, *, at=None, client=None):
    mark = pd.Timestamp(mark)
    start, end = mark - MINUTE, mark + MINUTE
    path = root / ARCHIVE / session.isoformat() / f"{symbol}.json"
    if client is None and not path.exists():
        return None
    return history_rows(path, symbol, start, end, end, client, feed=entry.FEED, available_by=at)


def compare_historical_rest(rows, quote, response, mark):
    event = timestamp(quote)
    if not mark - MINUTE <= event < mark:
        return {"status": "event_outside_preceding_minute"}
    if not event <= response <= mark:
        raise ValueError("REST quote event, response, and cutoff clocks disagree")

    identity = quote_key(event.value, quote)
    at_event = [row for when, row in rows if when == event]
    exact = sum(quote_key(event.value, row) == identity for row in at_event)
    newer = {when for when, _ in rows if event < when < mark}
    return {
        "status": "compared",
        "exact_records_at_snapshot_event": exact,
        "other_records_at_snapshot_event": len(at_event) - exact,
        "newer_event_timestamps_by_rest_response": sum(when <= response for when in newer),
        "newer_event_timestamps_after_response_before_cutoff": sum(
            when > response for when in newer
        ),
    }


def history_at(root, session, symbol, mark, at, *, rest_quote=None, rest_received=None):
    mark = pd.Timestamp(mark)
    observed = historical_rows(root, session, symbol, mark, at=at)
    if observed is None:
        return None
    rows, evidence = observed
    if any(first[0] > second[0] for first, second in pairwise(rows)):
        raise ValueError("Historical entry quote events are out of order")
    before = [(when, quote) for when, quote in rows if when < mark]
    after = [(when, quote) for when, quote in rows if when >= mark]
    report = {
        "status": "verified" if rows else "empty",
        "archive": evidence,
        **{
            side: {
                **checkpoint_cadence(part, boundary),
                "spread_sampling": spread_sampling(part, boundary - MINUTE, entry.FEED),
            }
            for side, part, boundary in (("before", before, mark), ("after", after, mark + MINUTE))
        },
    }
    if rest_quote is not None:
        report["rest_record_match"] = compare_historical_rest(
            before, rest_quote, rest_received, mark
        )
    return report


def snapshot_minus_history(receipt, histories):
    if receipt["status"] != "verified":
        return {}
    offsets = {}
    for symbol, history in histories.items():
        if history["status"] != "verified":
            continue
        median = history["before"]["spread_sampling"]["median_by_second_bps"]
        if median is not None:
            spread = receipt["report"]["symbols"][symbol]["quoted_spread_bps"]
            offsets[symbol] = round(spread - median, 6)
    return offsets


def audit(root, at, *, include_original_stream=False, reconcile_rest_history=False):
    sessions = {}
    for session, role in entry.SESSIONS.items():
        mark = entry.cutoff_for(session)
        path = root / entry.ARCHIVE / session.isoformat() / "capture.json"
        receipt = snapshot(at, mark, partial(regular_iex, path, session, at))
        rest, rest_received = {}, None
        if reconcile_rest_history and receipt["status"] == "verified":
            original = receipt["report"]
            rest = entry.read_verified_quote_rows(path, original)
            rest_received = pd.Timestamp(original["response_received_at_utc"])
        histories = {
            symbol: snapshot(
                at,
                mark + MINUTE,
                partial(
                    history_at,
                    root,
                    session,
                    symbol,
                    mark,
                    at,
                    rest_quote=rest.get(symbol),
                    rest_received=rest_received,
                ),
            )
            for symbol in entry.SYMBOLS
        }
        sessions[session.isoformat()] = {
            "session_role": role,
            "cutoff_utc": mark.isoformat(),
            "original_snapshot": receipt,
            "historical_event_time": histories,
            "snapshot_minus_preceding_minute_median_spread_bps": snapshot_minus_history(
                receipt, histories
            ),
        }
        if include_original_stream and session == entry.COMPARISON:
            try:
                observed = stream.read_window(root, session, mark, at, receipt)
            except UNREADABLE as error:
                observed = {"status": "unverified", "reason": str(error)}
            sessions[session.isoformat()]["original_iex_stream"] = observed
    return {
        "scope": "descriptive_iex_quote_context_at_employment_entry_cutoff",
        "feed": entry.FEED,
        "as_of_utc": at.isoformat(),
        "original_receipt_times_for_historical_quotes": "unobserved",
        "sessions": sessions,
    }


def collect(root, at, client):
    errors = []
    for session in entry.SESSIONS:
        mark = entry.cutoff_for(session)
        if at <= mark + MINUTE:
            continue
        for symbol in entry.SYMBOLS:
            try:
                historical_rows(root, session, symbol, mark, client=client)
            except UNREADABLE as error:
                errors.append(f"{session} {symbol} historical IEX quotes: {error}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp, help="UTC receipt cutoff for archive replay")
    parser.add_argument("--fetch", action="store_true", help="Collect missing historical windows")
    parser.add_argument("--retain", action="store_true", help="Keep the verified readout privately")
    parser.add_argument(
        "--include-original-stream", action="store_true", help="Replay the December 11 IEX stream"
    )
    parser.add_argument(
        "--reconcile-rest-history",
        action="store_true",
        help="Match the original REST book against completed historical pages",
    )
    args = parser.parse_args()
    if args.as_of is not None and args.fetch:
        parser.error("Fetching requires the current receipt clock")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        now = datetime.now(UTC)
        if args.as_of is not None and args.as_of > now:
            raise ValueError("The receipt cutoff cannot be in the future")
        errors = []
        if args.fetch:
            client = HistoricalClient(Credentials.from_environment())
            errors = collect(root, now, client)
        at = args.as_of or datetime.now(UTC)
        report = audit(
            root,
            at,
            include_original_stream=args.include_original_stream,
            reconcile_rest_history=args.reconcile_rest_history,
        )
        if args.include_original_stream:
            observed = report["sessions"][str(entry.COMPARISON)]["original_iex_stream"]
            if observed["status"] not in {"pending", "verified"}:
                errors.append(f"{entry.COMPARISON} original IEX stream: {observed['status']}")
        if args.retain:
            modes = []
            if args.include_original_stream:
                modes.append("original-stream")
            if args.reconcile_rest_history:
                modes.append("rest-history-reconciliation")
            variant = f"-with-{'-and-'.join(modes)}" if modes else ""
            destination = root / ARCHIVE / "reports" / f"{at:%Y%m%dT%H%M%S%fZ}{variant}.json"
            if _check(destination, collection=True) != destination:
                raise ValueError("Employment entry quote readout path contains a symlink")
            publish(destination, report)
            if json.loads(safe_read(destination)) != report:
                raise ValueError("Retained employment entry quote readout disagrees with replay")
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    for error in errors:
        print(error, file=sys.stderr)
    return 3 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
