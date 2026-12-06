"""Compare the first overnight historical quote retrieval with Monday's saved copy."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import audit_overnight_quote_rollout as rollout
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import decode_archived_pages, market_rows
from opening_receipt_publication import publish_timed_report, read_timed_report
from probe_delayed_sip_trades import CAPTURE_GRACE, DELAY
from public_http_receipt import now_utc, stamp
from quote_record_identity import compare_quote_records, quote_key

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient

WINDOW = "overnight_boundary"
SESSION = rollout.SESSIONS["launch"]
MINUTE = timedelta(minutes=1)
UNREADABLE = (*rollout.UNREADABLE, ArithmeticError)


def plan():
    periods, opening, closing = rollout.windows(SESSION)
    mark, feeds = periods[WINDOW]
    first = mark + 18 * MINUTE
    morning = opening.to_pydatetime() + 18 * MINUTE
    if first <= mark + rollout.WINDOW + DELAY + CAPTURE_GRACE:
        raise ValueError("First history query would overlap the delayed capture")
    return {
        "regular_session_date_et": SESSION.isoformat(),
        "boundary_utc": mark.isoformat(),
        "window_start_utc": (mark - rollout.WINDOW).isoformat(),
        "window_end_exclusive_utc": (mark + rollout.WINDOW).isoformat(),
        "regular_open_utc": opening.isoformat(),
        "regular_close_utc": closing.isoformat(),
        "feeds": list(feeds),
        "first_launch_utc": first.isoformat(),
        "first_cutoff_exclusive_utc": (first + 2 * MINUTE).isoformat(),
        "morning_launch_utc": morning.isoformat(),
        "readout_launch_utc": (opening + 40 * MINUTE).isoformat(),
        "readout_cutoff_exclusive_utc": (opening + 42 * MINUTE).isoformat(),
    }


def request_times(slot):
    return tuple(
        stamp(slot[key]) for key in ("boundary_utc", "regular_open_utc", "regular_close_utc")
    )


def collect_first(directory, slot, clock, client):
    mark, opening, closing = request_times(slot)
    outcomes = {}
    for feed in slot["feeds"]:
        try:
            observed = rollout.inspect_window(
                directory, WINDOW, feed, mark, opening, closing, clock, client
            )
        except UNREADABLE as error:
            observed = {"status": "invalid_archive", "reason": str(error)}
        outcomes[feed] = observed
    return outcomes


def visible_snapshot(directory, feed, slot, clock, not_before):
    if clock < not_before:
        return {
            "feed": feed,
            "status": "pending",
            "scheduled_retrieval_utc": not_before.isoformat(),
        }, None
    mark, opening, closing = request_times(slot)
    try:
        observed = rollout.inspect_window(
            directory, WINDOW, feed, mark, opening, closing, clock, None
        )
        if observed["status"] != "verified_archive":
            return observed, None
        path = safe_path(directory / f"{WINDOW}-{feed}.json")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != observed["receipt_sha256"]:
            raise ValueError("Overnight historical archive changed during verification")
        capture = json.loads(raw)
        handoffs = rollout.page_receipts(capture)
        body_receipts = observed.get("http_body_receipts_utc", [])
        first = stamp(body_receipts[0]) if body_receipts else handoffs[0]
        if first < not_before:
            raise ValueError("Historical response preceded its assigned retrieval window")
        pages = decode_archived_pages(
            capture, path.name, "quotes", rollout.quote_request(feed, mark), parse_float=Decimal
        )
        rows = market_rows(pages, "quotes", symbols=rollout.SYMBOLS)
        start, end = mark - rollout.WINDOW, mark + rollout.WINDOW
        identities = {
            symbol: {
                "before": Counter(
                    quote_key(event, row) for event, row in rows[symbol] if start <= event < mark
                ),
                "after": Counter(
                    quote_key(event, row) for event, row in rows[symbol] if mark <= event < end
                ),
            }
            for symbol in rollout.SYMBOLS
        }
        return observed, identities
    except UNREADABLE as error:
        return {"status": "invalid_archive", "reason": str(error)}, None


def counts(first, morning):
    diff = compare_quote_records(first, morning)
    return {
        "first_records": first.total(),
        "morning_records": morning.total(),
        "exact_matches": diff["exact_matches"],
        "first_only": diff["stream_only"],
        "morning_only": diff["historical_only"],
        "timestamps_with_unmatched_records_in_both": diff[
            "timestamps_with_unmatched_quotes_in_both_sources"
        ],
    }


def recheck(raw, available, first, morning, slot):
    retained = json.loads(raw)
    checked_at = stamp(retained["as_of_utc"])
    if checked_at > available or retained != audit(first, morning, slot, checked_at):
        raise ValueError(
            "Overnight quote comparison disagrees with the inputs visible at its audit clock"
        )
    return retained


def record_readout(first, morning, slot, clock):
    path = safe_path(first / "comparison.json")
    published = read_timed_report(path, clock)
    if published is not None:
        raw, available = published
        return "readout_already_recorded", recheck(raw, available, first, morning, slot)
    existing = path.is_file()
    report = (
        recheck(path.read_bytes(), clock, first, morning, slot)
        if existing
        else audit(first, morning, slot, clock)
    )
    publish_timed_report(path, report)
    return "readout_publication_recovered" if existing else "readout_recorded", report


def audit(first_directory, morning_directory, slot, clock):
    results = {}
    for feed in slot["feeds"]:
        first, before = visible_snapshot(
            first_directory, feed, slot, clock, stamp(slot["first_launch_utc"])
        )
        morning, after = visible_snapshot(
            morning_directory, feed, slot, clock, stamp(slot["morning_launch_utc"])
        )
        result = {"first": first, "morning": morning}
        if before is not None and after is not None:
            if stamp(first["last_page_retrieved_at_utc"]) >= stamp(slot["morning_launch_utc"]):
                result.update(status="overlapping_retrievals")
            else:
                result.update(
                    status="compared",
                    symbols={
                        symbol: {
                            part: counts(before[symbol][part], after[symbol][part])
                            for part in ("before", "after")
                        }
                        for symbol in rollout.SYMBOLS
                    },
                )
        else:
            result["status"] = "uncompared"
        results[feed] = result
    return {
        "scope": "overnight_same_feed_historical_quote_vintages_v1",
        **slot,
        "as_of_utc": clock.isoformat(),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("plan", "collect-due", "status", "run-readout-due", "verify")
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode not in {"status", "verify"} or args.as_of > clock):
        parser.error("Only status and verify accept a past --as-of clock")
    try:
        slot = plan()
        root = _check(args.root, collection=True)
        morning = safe_path(root / rollout.ARCHIVE / "launch")
        first = safe_path(morning / "first-overnight-retrieval")
        if args.mode == "plan":
            result = slot
        elif args.mode == "collect-due":
            if stamp(slot["first_launch_utc"]) <= clock < stamp(slot["first_cutoff_exclusive_utc"]):
                result = collect_first(
                    first, slot, clock, HistoricalReceiptClient(Credentials.from_environment())
                )
            else:
                result = {"status": "outside_collection_window"}
        elif args.mode == "run-readout-due" and not (
            stamp(slot["readout_launch_utc"]) <= clock < stamp(slot["readout_cutoff_exclusive_utc"])
        ):
            result = {"status": "outside_readout_window"}
        elif args.mode == "status":
            result = audit(first, morning, slot, args.as_of or clock)
        elif args.mode == "verify":
            published = read_timed_report(safe_path(first / "comparison.json"), args.as_of or clock)
            if published is None:
                result = {"status": "publication_not_observed"}
            else:
                raw, available = published
                result = {
                    "status": "verified",
                    "available_at_utc": available.isoformat(),
                    "comparison_sha256": sha256(raw).hexdigest(),
                    "comparison": recheck(raw, available, first, morning, slot),
                }
        else:
            status, report = record_readout(first, morning, slot, clock)
            result = {
                "status": status,
                "feed_status": {feed: row["status"] for feed, row in report["results"].items()},
            }
        print(json.dumps(result, indent=2, allow_nan=False))
    except (*UNREADABLE, MissingCredentials) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
