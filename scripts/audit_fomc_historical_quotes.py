"""Describe one feed's same-clock SPY and XLF liquidity around FOMC slots."""

import argparse
import json
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from statistics import median

import audit_fomc_quote_calendar as fed
import observe_fomc_quote_window as windows
import pandas as pd
from audit_employment_quote_window import SYMBOLS, WINDOW, summarize
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import usable_quote
from compare_iex_opening_quotes import history_rows
from opening_quote_clock import checkpoint_cadence, event_books
from quote_update_cadence import SECOND

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/fomc-quote-history-v1")
FEED_ARCHIVES = {"iex": ARCHIVE, "sip": Path("data/quarantine/fomc-quote-history-sip-v1")}
MEETINGS = (date(2026, 3, 18), date(2026, 4, 29), date(2026, 10, 28))


def matched_clock(session, mark):
    local = mark.astimezone(fed.EASTERN)
    return pd.Timestamp(datetime.combine(session, local.time(), fed.EASTERN)).tz_convert("UTC")


def spread_sampling(rows, start, feed):
    event_spreads = []
    last_by_second = {}
    for timestamp, books in event_books(rows, start, feed=feed):
        spread = None
        if len(books) == 1:
            (quote,) = books.values()
            if usable_quote(quote):
                bid, ask = quote["bp"], quote["ap"]
                spread = float(20_000 * (ask - bid) / (ask + bid))
                event_spreads.append(spread)
        last_by_second[(timestamp - start) // SECOND] = spread
    second_spreads = [spread for spread in last_by_second.values() if spread is not None]
    return {
        "unambiguous_timestamp_count": len(event_spreads),
        "median_by_unambiguous_timestamp_bps": round(median(event_spreads), 6)
        if event_spreads
        else None,
        "sampled_seconds": len(second_spreads),
        "seconds_without_update": WINDOW // SECOND - len(last_by_second),
        "seconds_with_unusable_or_conflicting_latest": len(last_by_second) - len(second_spreads),
        "median_by_second_bps": round(median(second_spreads), 6) if second_spreads else None,
    }


def window_metrics(rows, mark, *, feed="iex"):
    if any(first[0] > second[0] for first, second in pairwise(rows)):
        raise ValueError("Historical quote timestamps are out of order")
    end = mark + WINDOW
    before = [(event, row) for event, row in rows if event < mark]
    after = [(event, row) for event, row in rows if event >= mark]
    spreads = summarize(rows, mark - WINDOW, mark, end)
    return {
        name: {
            **checkpoint_cadence(window, cutoff, feed=feed),
            "median_spread_bps": spreads[name]["median_spread_bps"],
            "spread_sampling": spread_sampling(window, cutoff - WINDOW, feed),
        }
        for name, window, cutoff in (("before", before, mark), ("after", after, end))
    }


def read_window(root, session, checkpoint, mark, client, *, feed):
    label = session.isoformat()
    (market,) = schedule(label, label).itertuples()
    start, end = mark - WINDOW, mark + WINDOW
    if not market.open <= start < end <= market.close:
        raise ValueError("FOMC context window falls outside the regular equity session")
    folder = root / FEED_ARCHIVES[feed] / label / checkpoint
    result = {}
    for symbol in SYMBOLS:
        path = windows.checked_path(folder / f"{symbol}.json")
        if client is None and not path.exists():
            result[symbol] = {"status": "not_observed"}
            continue
        rows, source = history_rows(path, symbol, start, end, end, client, feed=feed)
        result[symbol] = {
            "status": "observed" if rows else "empty",
            **window_metrics(rows, mark, feed=feed),
            "archive": source,
        }
    return {"scheduled_mark_utc": mark.isoformat(), "symbols": result}


def audit(root, client, checked_at, *, feed="iex"):
    pairs = []
    for meeting in MEETINGS:
        folder = windows.checked_path(root / fed.ARCHIVE / meeting.isoformat())
        _, release = windows.latest_verified(folder, meeting, checked_at)
        comparison = meeting - timedelta(days=7)
        projections = release["sources"]["annual"]["economic_projections_planned"]
        pair = {
            "meeting_session_et": meeting.isoformat(),
            "comparison_session_et": comparison.isoformat(),
            "fed_calendar_receipt_sha256": release["source_receipt_sha256"],
            "economic_projections_planned": projections,
            "checkpoints": {},
        }
        for checkpoint in windows.SLOTS:
            mark = pd.Timestamp(windows.slot_time(release, checkpoint))
            if checked_at <= mark + WINDOW:
                raise ValueError("Historical context requires completed observation windows")
            pair["checkpoints"][checkpoint] = {
                "meeting": read_window(root, meeting, checkpoint, mark, client, feed=feed),
                "comparison": read_window(
                    root, comparison, checkpoint, matched_clock(comparison, mark), client, feed=feed
                ),
            }
        pairs.append(pair)
    return {
        "scope": "fomc_quote_context_in_fixed_midweek_pairs",
        "feed": feed,
        "clock": "market_event_time_only",
        "original_quote_receipt_times": "unobserved",
        "pairs": pairs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect missing quote windows")
    parser.add_argument("--feed", choices=FEED_ARCHIVES, default="iex")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private receipt archive")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        result = audit(root, client, pd.Timestamp.now(tz="UTC"), feed=args.feed)
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
