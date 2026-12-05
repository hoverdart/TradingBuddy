"""Compare receipt-visible IEX opening quotes with later IEX quote history."""

import argparse
import json
from collections import Counter
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import (
    archived_response_bytes,
    decode_archived_pages,
    market_rows,
    timestamp,
    usable_quote,
)
from opening_quote_clock import BOOK_FIELDS, MINUTE_NS, LatestBook, boundary_state, later_book
from opening_receipt_publication import now_utc, publish_timed_report, read_timed_report
from probe_alpaca_stream import (
    MINUTE,
    MODEL_MINUTES,
    QUOTE_FRAMES_FILE,
    RESEARCH_MINUTES,
    SYMBOLS,
    decode_message,
    opening_archive,
    opening_bounds,
)
from quote_record_identity import compare_quote_records, quote_key
from verify_alpaca_stream import safe_read, verify_attempt

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient

PREFLIGHT = Path("data/quarantine/iex-opening-quote-transport-preflight/20261204T161000Z")
PREFLIGHT_SESSION = date(2026, 12, 4)
PREFLIGHT_START = pd.Timestamp("2026-12-04T16:10:00Z")
PREFLIGHT_DEADLINE = PREFLIGHT_START + pd.Timedelta(seconds=65)


def quote_request(symbol, opening, end, *, feed="iex"):
    if feed not in {"iex", "sip"}:
        raise ValueError("Expected an explicit IEX or SIP historical quote feed")
    return {
        "symbols": symbol,
        "feed": feed,
        "start": opening.isoformat(),
        "end": (end - pd.Timedelta(nanoseconds=1)).isoformat(),
        "asof": "-",
        "sort": "asc",
        "limit": 10000,
    }


def quote_books(rows, opening, minutes, *, match_events=None):
    slots = {symbol: {} for symbol in SYMBOLS}
    records = {symbol: Counter() for symbol in SYMBOLS}
    receipts = {symbol: {} for symbol in SYMBOLS}
    start = opening.value
    for symbol, stamp, row, received in rows:
        if symbol not in SYMBOLS:
            raise ValueError("Unexpected IEX comparison symbol")
        if received is not None and received < stamp:
            raise ValueError("IEX quote event is dated after receipt")
        event_ns = stamp.value
        if not 0 <= event_ns - start < minutes * MINUTE_NS:
            raise ValueError("Quote event outside the exact comparison window")
        records[symbol][quote_key(event_ns, row)] += 1
        book = tuple(row.get(field) for field in BOOK_FIELDS)
        if received is not None and match_events is not None and event_ns in match_events[symbol]:
            receipts[symbol].setdefault((event_ns, book), received)
        usable = usable_quote(row)
        if usable and (row.get("bx"), row.get("ax")) != ("V", "V"):
            raise ValueError("Two-sided quote has an unexpected IEX venue")
        visible_at = max(event_ns + 1, received.value) if received is not None else event_ns + 1
        index = (visible_at - start - 1) // MINUTE_NS
        if index >= minutes:
            continue
        symbol_slots = slots[symbol]
        latest = symbol_slots.get(index)
        if latest is None or event_ns > latest.event_ns:
            latest = symbol_slots[index] = LatestBook(event_ns, {})
        if event_ns == latest.event_ns:
            latest.add(book, received, usable)
    return slots, records, receipts


def stream_rows(raw, opening, end, *, received_through=None):
    """Read quote events from ordered, verified receipt envelopes."""
    for line in BytesIO(raw):
        frame = json.loads(line)
        received = timestamp({"t": frame["received_at"]})
        if received_through is not None and received > received_through:
            break
        for row in decode_message(frame["raw"], parse_float=Decimal):
            if row["T"] == "q":
                event = timestamp(row)
                if opening <= event < end:
                    yield row["S"], event, row, received


def compare_at_boundary(live, history, receipts, boundary):
    later_receipt = None
    if history is None:
        status = "historical_quote_missing"
    elif len(history.books) > 1:
        status = "historical_books_conflict"
    elif live is not None and len(live.books) > 1:
        status = "receipt_visible_books_conflict"
    elif live is None or history.event_ns > live.event_ns:
        book = next(iter(history.books))
        later_receipt = receipts.get((history.event_ns, book))
        if later_receipt is not None and later_receipt <= boundary:
            raise ValueError("Quote received by the boundary was absent from the receipt view")
        status = (
            "historical_newer_received_after_boundary"
            if later_receipt is not None
            else "historical_newer_unmatched_in_capture"
        )
    elif history.event_ns < live.event_ns:
        status = "historical_quote_older"
    elif history.books.keys() != live.books.keys():
        status = "same_event_different_books"
    else:
        status = "same_event_and_book"
    return {
        "status": status,
        "receipt_visible": boundary_state(live, boundary),
        "historical_event_only": boundary_state(history, boundary),
        **({"matched_late_receipt_at_utc": later_receipt.isoformat()} if later_receipt else {}),
    }


def compare_window(raw, historical, opening, minutes, proof):
    end = opening + minutes * MINUTE
    history_slots, history_counts, _ = quote_books(historical, opening, minutes)
    match_events = {
        symbol: {book.event_ns for book in slots.values()}
        for symbol, slots in history_slots.items()
    }
    live_slots, stream_counts, receipts = quote_books(
        stream_rows(raw, opening, end), opening, minutes, match_events=match_events
    )
    current_live = dict.fromkeys(SYMBOLS)
    current_history = dict.fromkeys(SYMBOLS)
    cutoffs = []
    for slot in range(minutes):
        boundary = opening + (slot + 1) * MINUTE
        comparisons = {}
        for symbol in SYMBOLS:
            if slot in live_slots[symbol]:
                current_live[symbol] = later_book(current_live[symbol], live_slots[symbol][slot])
            if slot in history_slots[symbol]:
                current_history[symbol] = later_book(
                    current_history[symbol], history_slots[symbol][slot]
                )
            comparisons[symbol] = compare_at_boundary(
                current_live[symbol], current_history[symbol], receipts[symbol], boundary
            )
        cutoffs.append({"boundary_utc": boundary.isoformat(), "symbols": comparisons})
    projected = [
        {
            "boundary_utc": cutoff["boundary_utc"],
            "symbols": {
                symbol: result["receipt_visible"] for symbol, result in cutoff["symbols"].items()
            },
        }
        for cutoff in cutoffs
    ]
    if projected != proof["cutoffs"]:
        raise ValueError("Receipt projection disagrees with original quote verification")
    return {
        "quote_record_comparison": {
            symbol: compare_multiplicity(stream_counts[symbol], history_counts[symbol])
            for symbol in SYMBOLS
        },
        "cutoffs": cutoffs,
    }


def compare_multiplicity(stream, historical):
    return {
        **compare_quote_records(stream, historical),
        "extra_stream_copies_of_historical_identities": sum(
            count for key, count in (stream - historical).items() if key in historical
        ),
        "extra_historical_copies_of_stream_identities": sum(
            count for key, count in (historical - stream).items() if key in stream
        ),
    }


def history_rows(source, symbol, opening, end, finished, client, *, feed="iex", available_by=None):
    """Validate a complete query, or withhold it until all its pages were retrieved."""
    if _check(source, collection=True) != source:
        raise ValueError("Historical quote path contains a symlink")
    request = quote_request(symbol, opening, end, feed=feed)
    raw = archived_response_bytes(source, "quotes", request, client)
    capture = json.loads(raw)
    clocks = [timestamp({"t": page["retrieved_at_utc"]}) for page in capture["pages"]]
    if available_by is not None and any(clock > available_by for clock in clocks):
        return None
    pages = decode_archived_pages(capture, source.name, "quotes", request, parse_float=Decimal)
    rows = market_rows(pages, "quotes", symbols=(symbol,))[symbol]
    if clocks != sorted(clocks) or clocks[0] <= finished or clocks[-1] > pd.Timestamp.now(tz="UTC"):
        raise ValueError("Historical quote page receipts disagree with the comparison clock")
    evidence = {
        "request": request,
        "archive_sha256": sha256(raw).hexdigest(),
        "page_receipts_utc": [clock.isoformat() for clock in clocks],
    }
    if any("response_received_at_utc" in page for page in capture["pages"]):
        if not all("response_received_at_utc" in page for page in capture["pages"]):
            raise ValueError("Historical quote query mixes recorded and missing HTTP body clocks")
        body_clocks = [
            timestamp({"t": page["response_received_at_utc"]}) for page in capture["pages"]
        ]
        if body_clocks[0] <= finished or any(
            body < previous or body > handoff
            for body, previous, handoff in zip(
                body_clocks, [finished, *clocks[:-1]], clocks, strict=True
            )
        ):
            raise ValueError("Historical quote HTTP body receipt disagrees with its page handoff")
        evidence["http_body_receipts_utc"] = [clock.isoformat() for clock in body_clocks]
    return rows, evidence


def verified_quote_capture(archive, session, opening, deadline, minutes, *, preflight):
    manifest = safe_read(archive / "manifest.json")
    verification_bytes = safe_read(archive / "verification.json")
    retained = json.loads(verification_bytes)
    if preflight:
        if retained["scope"] != "regular_session_transport_preflight":
            raise ValueError("Use the original regular-session preflight receipt")
        retained = retained["verification"]
    checked = verify_attempt(archive, session, opening, deadline, minutes=minutes)
    if retained != checked or sha256(manifest).hexdigest() != checked["manifest_sha256"]:
        raise ValueError("Original IEX capture verification disagrees with the archive")
    proof = checked.get("quote_observations", {})
    if proof.get("status") != "verified":
        raise ValueError("Comparison requires continuously verified opening quote receipts")
    frames = safe_read(archive / QUOTE_FRAMES_FILE)
    if sha256(frames).hexdigest() != proof["frames_sha256"]:
        raise ValueError("IEX quote frames changed during verification")
    finished = timestamp({"t": json.loads(manifest)["finished_at"]})
    return frames, checked, finished, sha256(verification_bytes).hexdigest()


def compare(
    archive, session, opening, deadline, minutes, client, *, preflight, verification_as_of=None
):
    publication = None
    if verification_as_of is not None:
        publication = read_timed_report(archive / "verification.json", verification_as_of)
        if publication is None:
            raise ValueError("IEX opening verification publication is unavailable")
    frames, checked, finished, verification_sha256 = verified_quote_capture(
        archive, session, opening, deadline, minutes, preflight=preflight
    )
    if publication is not None:
        raw, available = publication
        if sha256(raw).hexdigest() != verification_sha256 or available < finished:
            raise ValueError("IEX opening verification publication disagrees with capture replay")
    opening = pd.Timestamp(opening)
    end = opening + minutes * MINUTE
    evidence = {}

    def historical_quotes():
        for symbol in SYMBOLS:
            source = archive / "same-feed-history" / f"{symbol}.json"
            rows, evidence[symbol] = history_rows(source, symbol, opening, end, finished, client)
            for stamp, row in rows:
                yield symbol, stamp, row, None
            del rows

    proof = checked["quote_observations"]
    result = compare_window(frames, historical_quotes(), opening, minutes, proof)
    if minutes == RESEARCH_MINUTES:
        result["opening_range_minutes"] = MODEL_MINUTES
    return {
        "scope": "iex_regular_session_preflight_quote_comparison"
        if preflight
        else "iex_opening_quote_comparison",
        "session_date_et": session.isoformat(),
        "feed": "iex",
        "stream_manifest_sha256": checked["manifest_sha256"],
        "stream_verification_sha256": verification_sha256,
        "stream_quote_frames_sha256": proof["frames_sha256"],
        "historical_receipts": evidence,
        **result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--session", type=date.fromisoformat)
    parser.add_argument("--minutes", type=int, choices=(MODEL_MINUTES, RESEARCH_MINUTES))
    parser.add_argument("--fetch", action="store_true", help="Collect absent same-feed history")
    parser.add_argument(
        "--require-published-verification",
        action="store_true",
        help="Require a visible verification publication before a session comparison",
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if args.preflight and args.minutes is not None:
        parser.error("--minutes requires --session")
    if args.preflight and args.require_published_verification:
        parser.error("--require-published-verification requires --session")
    try:
        root = _check(args.root, collection=True)
        if args.preflight:
            archive = root / PREFLIGHT
            session = PREFLIGHT_SESSION
            opening, minutes = PREFLIGHT_START.to_pydatetime(), 1
            deadline = PREFLIGHT_DEADLINE.to_pydatetime()
        else:
            session, minutes = args.session, args.minutes or MODEL_MINUTES
            opening, deadline = opening_bounds(session, minutes=minutes)
            parent = opening_archive(root, session, minutes)
            if _check(parent, collection=True) != parent:
                raise ValueError("Opening capture path contains a symlink")
            attempts = sorted(parent.glob("iex-*"))
            if len(attempts) != 1:
                raise ValueError("Select a session with one verified opening capture")
            (archive,) = attempts
        if _check(archive, collection=True) != archive:
            raise ValueError("Opening capture path contains a symlink")
        client = HistoricalReceiptClient(Credentials.from_environment()) if args.fetch else None
        report = compare(
            archive,
            session,
            opening,
            deadline,
            minutes,
            client,
            preflight=args.preflight,
            verification_as_of=now_utc() if args.require_published_verification else None,
        )
        destination = archive / "quote-history-reconciliation.json"
        publish_timed_report(destination, report)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "quote_record_comparison": report["quote_record_comparison"],
                "boundary_status_counts": dict(
                    Counter(
                        item["status"]
                        for row in report["cutoffs"]
                        for item in row["symbols"].values()
                    )
                ),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
