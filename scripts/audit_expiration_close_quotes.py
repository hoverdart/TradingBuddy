"""Compare historical ETF quote conditions around two fixed monthly expirations."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from compare_iex_opening_quotes import history_rows
from opening_quote_clock import MINUTE, checkpoint_cadence
from quote_second_spreads import spread_sampling

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/expiration-close-quotes-v1")
EXPIRATIONS = (date(2026, 10, 16), date(2026, 11, 20))
SYMBOLS = ("SPY", "XLF")
FEEDS = ("iex", "sip")
WINDOWS = {"preceding_reference": 10, "final_regular_minute": 0}


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("Expiration quote evidence path contains a symlink")
    return path


def session_windows(day):
    label = day.isoformat()
    calendar = schedule(label, label)
    if len(calendar) != 1 or day.weekday() != 4:
        raise ValueError("The expiration study requires a Friday session")
    opening, close = calendar.iloc[0][["open", "close"]]
    if close - opening != timedelta(hours=6, minutes=30):
        raise ValueError("The expiration study requires a full equity session")
    return {
        name: (close - (offset + 1) * MINUTE, close - offset * MINUTE)
        for name, offset in WINDOWS.items()
    }


def quote_window(folder, symbol, start, end, client, *, feed):
    path = checked(folder / f"{symbol}.json")
    if client is None and not path.exists():
        return {"status": "not_observed"}
    rows, source = history_rows(path, symbol, start, end, end, client, feed=feed)
    cadence = checkpoint_cadence(rows, end, feed=feed)
    spread = spread_sampling(rows, start, feed)
    return {
        "status": "observed" if rows else "empty",
        "records": cadence["records"],
        "longest_event_gap_ms": cadence["max_gap_including_window_edges_ms"],
        "spread_sampling": spread,
        "archive": source,
    }


def read_day(root, session, client, checked_at, *, feed):
    windows = session_windows(session)
    if checked_at <= windows["final_regular_minute"][1]:
        raise ValueError("Historical expiration context requires a completed session")
    return {
        name: {
            "start_utc": start.isoformat(),
            "end_utc": end.isoformat(),
            "symbols": {
                symbol: quote_window(
                    root / ARCHIVE / feed / session.isoformat() / name,
                    symbol,
                    start,
                    end,
                    client,
                    feed=feed,
                )
                for symbol in SYMBOLS
            },
        }
        for name, (start, end) in windows.items()
    }


def spread_changes(windows):
    changes = {}
    for symbol in SYMBOLS:
        earlier, final = (windows[window]["symbols"][symbol] for window in WINDOWS)
        if earlier["status"] == final["status"] == "observed":
            before = earlier["spread_sampling"]["median_by_second_bps"]
            after = final["spread_sampling"]["median_by_second_bps"]
            if before is not None and after is not None:
                changes[symbol] = round(after - before, 6)
    return changes


def audit(root, client, checked_at, *, feed):
    pairs = []
    for expiry in EXPIRATIONS:
        earlier = expiry - timedelta(days=7)
        expiration = read_day(root, expiry, client, checked_at, feed=feed)
        comparison = read_day(root, earlier, client, checked_at, feed=feed)
        changes_expiry = spread_changes(expiration)
        changes_comparison = spread_changes(comparison)
        pairs.append(
            {
                "expiration_session_et": expiry.isoformat(),
                "comparison_session_et": earlier.isoformat(),
                "expiration_windows": expiration,
                "comparison_windows": comparison,
                "expiration_final_minus_reference_spread_bps": changes_expiry,
                "comparison_final_minus_reference_spread_bps": changes_comparison,
                "expiration_minus_comparison_spread_change_bps": {
                    symbol: round(changes_expiry[symbol] - changes_comparison[symbol], 6)
                    for symbol in SYMBOLS
                    if symbol in changes_expiry and symbol in changes_comparison
                },
            }
        )
    return {
        "scope": "descriptive_expiration_close_quote_context",
        "feed": feed,
        "original_quote_receipt_times": "unobserved",
        "pairs": pairs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", required=True, choices=FEEDS)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(root, client, pd.Timestamp.now(tz="UTC"), feed=args.feed)
        if args.retain:
            complete = all(
                context["status"] in {"observed", "empty"}
                for pair in report["pairs"]
                for role in ("expiration_windows", "comparison_windows")
                for window in pair[role].values()
                for context in window["symbols"].values()
            )
            if not complete:
                raise ValueError("Archive both historical pairs before retaining the audit")
            publish(checked(root / ARCHIVE / args.feed / "report.json"), report)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
