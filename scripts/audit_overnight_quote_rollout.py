"""Measure historical quote coverage around the December 2026 overnight SIP rollout."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

from audit_employment_quote_window import HISTORICAL_DELAY, NEW_YORK, SYMBOLS, WINDOW, summarize
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import (
    archived_body_receipts,
    archived_response_bytes,
    decode_archived_pages,
    market_rows,
)

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, FetchError, MissingCredentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/overnight-quote-rollout-v1")
SESSIONS = {"reference": date(2026, 11, 30), "launch": date(2026, 12, 7)}
EARLY_WINDOW = "early_session"
WINDOW_NAMES = ("overnight_boundary", EARLY_WINDOW, "regular_open")
UNREADABLE = (OSError, ValueError, KeyError, TypeError, OverflowError)


def windows(session):
    calendar = schedule(session.isoformat(), session.isoformat())
    if len(calendar) != 1:
        raise ValueError("Overnight comparison requires a regular exchange session")
    opening, closing = calendar.iloc[0][["open", "close"]]
    prior_evening = datetime.combine(session - timedelta(days=1), time(21), NEW_YORK)
    periods = {"overnight_boundary": (prior_evening.astimezone(UTC), ("sip", "boats"))}
    if session == SESSIONS["launch"]:
        early_open = datetime.combine(session, time(4), NEW_YORK).astimezone(UTC)
        periods[EARLY_WINDOW] = (early_open, ("sip",))
    periods["regular_open"] = (opening.to_pydatetime(), ("sip",))
    return periods, opening, closing


def quote_request(feed, mark):
    return {
        "symbols": ",".join(SYMBOLS),
        "feed": feed,
        "start": (mark - WINDOW).isoformat(),
        "end": (mark + WINDOW).isoformat(),
        "asof": "-",
        "sort": "asc",
        "limit": 10000,
    }


def inspect_window(directory, window_name, feed, mark, opening, closing, at, client):
    metadata = {
        "feed": feed,
        "boundary_utc": mark.isoformat(),
        "original_quote_receipt_times": "unobserved",
    }
    start, end = mark - WINDOW, mark + WINDOW
    due = end + HISTORICAL_DELAY
    if at < due:
        return {**metadata, "status": "pending", "eligible_for_retrieval_at_utc": due.isoformat()}
    path = safe_path(directory / f"{window_name}-{feed}.json")
    failure = safe_path(directory / f"{window_name}-{feed}-unavailable.json")
    params = quote_request(feed, mark)
    if failure.is_file():
        result = json.loads(failure.read_bytes())
        observed = utc(datetime.fromisoformat(result["received_at_utc"]))
        if observed > at:
            return {**metadata, "status": "not_observed"}
        if path.exists():
            raise ValueError("Both a quote archive and a refusal exist for the same request")
        if result["request"] != params or observed < due:
            raise ValueError("Archived quote refusal request disagrees")
        return {**metadata, "status": "request_failed", "failure": result}
    existing = path.is_file()
    if not existing and client is None:
        return {**metadata, "status": "not_observed"}
    try:
        raw = (
            path.read_bytes()
            if existing
            else archived_response_bytes(path, "quotes", params, client)
        )
    except FetchError as error:
        refusal = {
            "request": params,
            "received_at_utc": datetime.now(UTC).isoformat(),
            "http_status": error.status,
            "provider_code": error.code,
            "entitlement_refusal": error.entitlement_refusal,
            "response_body_sha256": error.body_hash or None,
        }
        publish(failure, refusal)
        return {**metadata, "status": "request_failed", "failure": refusal}
    capture = json.loads(raw)
    receipts = page_receipts(capture)
    if existing and any(receipt > at for receipt in receipts):
        return {**metadata, "status": "not_observed"}
    if not receipts or receipts[0] < due or receipts != sorted(receipts):
        raise ValueError("Historical quote receipt times disagree with the retrieval window")
    body_receipts = archived_body_receipts(capture["pages"], receipts, due)
    pages = list(decode_archived_pages(capture, path.name, "quotes", params, parse_float=Decimal))
    if any("next_page_token" not in page for page in pages):
        raise ValueError("Historical quote pagination metadata is absent")
    market = market_rows(pages, "quotes", symbols=SYMBOLS)
    summaries = {}
    for symbol in SYMBOLS:
        rows = market[symbol]
        if any(previous[0] > following[0] for previous, following in pairwise(rows)):
            raise ValueError("Historical quote times are out of order within a symbol")
        summaries[symbol] = {
            **summarize(rows, start, mark, end),
            "events_in_regular_session": sum(
                opening <= event < closing for event, _ in rows if event < end
            ),
            "observed_event_dates_et": sorted(
                {event.tz_convert(NEW_YORK).date().isoformat() for event, _ in rows if event < end}
            ),
        }
    return {
        **metadata,
        "status": "verified_archive",
        "start_utc_inclusive": start.isoformat(),
        "end_utc_exclusive": end.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "page_count": len(pages),
        "last_page_retrieved_at_utc": receipts[-1].isoformat(),
        **body_receipts,
        "symbols": summaries,
    }


def page_receipts(capture):
    return [utc(datetime.fromisoformat(page["retrieved_at_utc"])) for page in capture["pages"]]


def audit(directory, session, at, client=None, *, window=None):
    at = utc(at)
    periods, opening, closing = windows(session)
    if window is not None:
        if window not in periods:
            raise ValueError(f"The {window} window is not configured for {session}")
        periods = {window: periods[window]}
    return {
        "scope": "historical_quote_coverage_and_spreads_only",
        "regular_session_date_et": session.isoformat(),
        "windows": {
            name: {
                feed: inspect_window(directory, name, feed, mark, opening, closing, at, client)
                for feed in feeds
            }
            for name, (mark, feeds) in periods.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=tuple(SESSIONS))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect missing historical windows")
    parser.add_argument("--as-of", type=datetime.fromisoformat, help="Replay a past audit cutoff")
    parser.add_argument("--window", choices=WINDOW_NAMES, help="Select one registered time window")
    args = parser.parse_args()
    try:
        now = datetime.now(UTC)
        cutoff = utc(args.as_of) if args.as_of is not None else now
        if cutoff > now or (args.as_of and args.fetch):
            raise ValueError("A past audit cutoff requires archive-only replay")
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        directory = safe_path(root / ARCHIVE / args.phase)
        client = HistoricalReceiptClient(Credentials.from_environment()) if args.fetch else None
        report = audit(directory, SESSIONS[args.phase], cutoff, client, window=args.window)
        states = {
            source["status"] for group in report["windows"].values() for source in group.values()
        }
        if args.as_of is None and not states & {"pending", "not_observed"}:
            name = f"{args.window}-report.json" if args.window else "report.json"
            publish(safe_path(directory / name), report)
    except (*UNREADABLE, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return 3 if states & {"pending", "not_observed"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
