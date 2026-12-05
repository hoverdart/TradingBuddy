"""Check separate IEX and SIP five-minute and daily bar archives on the frozen gap dates."""

import argparse
import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
import yaml
from audit_approved_feed_coverage import ARCHIVE
from audit_iex_gap_session_quote_grid import BAR_RECHECK_SHA256, read_bar_gap_case
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import (
    archived_response_bytes,
    decode_archived_pages,
    market_rows,
    positive,
    timestamp,
)
from probe_alpaca_stream import SYMBOLS

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

TIMEFRAMES = ("5Min", "1Day")
FEEDS = ("iex", "sip")
NEW_YORK = "America/New_York"


def eastern_day_bounds(day):
    local_date = pd.Timestamp(day)
    start, end = (
        stamp.tz_localize(NEW_YORK).tz_convert("UTC")
        for stamp in (local_date, local_date + pd.Timedelta(days=1))
    )
    return start, end


def timeframe_window(day, session, timeframe):
    if timeframe == "1Day":
        start, end = eastern_day_bounds(day)
        return start, end, pd.DatetimeIndex([start])
    if timeframe == "5Min":
        start, end = session.open, session.close
        return start, end, pd.date_range(start, end, freq="5min", inclusive="left")
    raise ValueError("Expected the fixed five-minute or daily diagnostic")


def bar_coverage(rows, expected):
    available = pd.DatetimeIndex([stamp for stamp, _ in rows], tz="UTC")
    if not available.is_monotonic_increasing or available.has_duplicates:
        raise ValueError("Unexpected bar timestamp order or duplicate")
    if len(available.difference(expected)):
        raise ValueError("Bar timestamp outside the requested timeframe grid")
    positive_volume = 0
    for _, row in rows:
        opening, high, low, close, volume = (row[field] for field in ("o", "h", "l", "c", "v"))
        if (
            not all(positive(price) for price in (opening, high, low, close))
            or not low <= min(opening, close) <= max(opening, close) <= high
            or type(volume) not in (int, Decimal)
            or not Decimal(volume).is_finite()
            or volume < 0
        ):
            raise ValueError("Malformed historical bar")
        positive_volume += positive(volume)
    return {
        "expected_bars": len(expected),
        "records": len(rows),
        "positive_volume_bars": positive_volume,
    }


def bar_request(feed, timeframe, start, end, symbols):
    return {
        "symbols": ",".join(symbols),
        "feed": feed,
        "timeframe": timeframe,
        "adjustment": "raw",
        "asof": "-",
        "sort": "asc",
        "limit": 10000,
        "start": start.isoformat(),
        "end": (end - pd.Timedelta(nanoseconds=1)).isoformat(),
    }


def read_bar_window(path, request, end, client, *, expected_sha256=None):
    if _check(path, collection=True) != path:
        raise ValueError("Bar archive path contains a symlink")
    raw = archived_response_bytes(path, "bars", request, client)
    fingerprint = sha256(raw).hexdigest()
    if expected_sha256 is not None and fingerprint != expected_sha256:
        raise ValueError("Changed historical bar receipt")
    capture = json.loads(raw)
    payloads = decode_archived_pages(capture, path.name, "bars", request, parse_float=Decimal)
    rows = market_rows(payloads, "bars", symbols=request["symbols"].split(","))
    clocks = [timestamp({"t": page["retrieved_at_utc"]}) for page in capture["pages"]]
    if clocks != sorted(clocks) or not end <= clocks[0] <= clocks[-1] <= pd.Timestamp.now(tz="UTC"):
        raise ValueError("Bar archive retrieval receipts are outside the comparison clock")
    return rows, {
        "request": request,
        "archive_sha256": fingerprint,
        "page_receipts_utc": [clock.isoformat() for clock in clocks],
    }


def read_timeframe(
    path, feed, timeframe, start, end, expected, client, *, regular_session=None, symbols=SYMBOLS
):
    request = bar_request(feed, timeframe, start, end, symbols)
    rows, receipt = read_bar_window(path, request, end, client)
    coverage = {symbol: bar_coverage(rows[symbol], expected) for symbol in symbols}
    if regular_session is not None:
        for symbol, results in coverage.items():
            del results["expected_bars"]
            results["session_segments"] = minute_segments(rows[symbol], regular_session)
    return {**receipt, "symbols": coverage}


def minute_segments(rows, session):
    segments = {
        label: {"records": 0, "positive_volume_bars": 0}
        for label in ("before_regular_open", "regular", "after_regular_close")
    }
    for stamp, row in rows:
        if stamp < session.open:
            segment = segments["before_regular_open"]
        elif stamp < session.close:
            segment = segments["regular"]
        else:
            segment = segments["after_regular_close"]
        segment["records"] += 1
        segment["positive_volume_bars"] += positive(row["v"])
    return segments


def read_instrument_screen(path):
    raw = path.read_bytes()
    config = yaml.safe_load(raw)
    if not isinstance(config, dict):
        raise ValueError("Expected a frozen instrument-screen mapping")
    candidates, context = config["candidates"], config["context"]
    if (
        config["frozen"] is not True
        or not isinstance(candidates, list)
        or not isinstance(context, list)
        or not candidates
        or not context
    ):
        raise ValueError("Expected a frozen screen with candidates and market context")
    symbols = (*candidates, *context)
    if any(
        not isinstance(symbol, str)
        or not symbol
        or "," in symbol
        or any(char.isspace() for char in symbol)
        for symbol in symbols
    ) or len(set(symbols)) != len(symbols):
        raise ValueError("Expected distinct symbols in the frozen screen")
    return symbols, {
        "sha256": sha256(raw).hexdigest(),
        "candidates": candidates,
        "context": context,
    }


def audit(archive, client, *, screen_path=None):
    case = read_bar_gap_case(archive)
    bars_archive = archive / "opening-gap-bar-timeframes"
    scope = "historical_bar_timeframe_coverage_for_iex_gap_and_adjacent_sessions"
    symbols = SYMBOLS
    source = {}
    if screen_path is not None:
        symbols, evidence = read_instrument_screen(screen_path)
        source["instrument_screen"] = evidence
        bars_archive = archive / "opening-gap-bar-timeframes-screen"
        scope = "frozen_screen_bar_timeframe_coverage_for_iex_gap_and_adjacent_sessions"
    result = {
        "scope": scope,
        "bar_recheck_sha256": BAR_RECHECK_SHA256,
        "gap_session_et": case["gap_session_et"],
        **source,
        "sessions": {},
    }
    for day, baseline in sorted(case["sessions"].items()):
        (session,) = schedule(day, day).itertuples()
        results = {"1Min_iex": baseline} if screen_path is None else {}
        for timeframe in TIMEFRAMES:
            start, end, expected = timeframe_window(day, session, timeframe)
            results[timeframe] = {
                feed: read_timeframe(
                    bars_archive / day / f"{timeframe}-{feed}.json",
                    feed,
                    timeframe,
                    start,
                    end,
                    expected,
                    client,
                    symbols=symbols,
                )
                for feed in FEEDS
            }
        start, end = eastern_day_bounds(day)
        grid = pd.date_range(start, end, freq="min", inclusive="left")
        results["1Min_all_hours"] = {
            feed: read_timeframe(
                bars_archive / day / f"1Min-all-hours-{feed}.json",
                feed,
                "1Min",
                start,
                end,
                grid,
                client,
                regular_session=session,
                symbols=symbols,
            )
            for feed in FEEDS
        }
        result["sessions"][day] = results
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect absent scoped bar receipts")
    parser.add_argument(
        "--instrument-screen", action="store_true", help="Use the frozen ETF screen"
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = root / ARCHIVE
        if _check(archive, collection=True) != archive:
            raise ValueError("Timeframe archive path contains a symlink")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        screen_path = (
            Path(__file__).resolve().parents[1] / "configs" / "instrument_screen_v0.yaml"
            if args.instrument_screen
            else None
        )
        report = audit(archive, client, screen_path=screen_path)
        name = (
            "opening-gap-bar-timeframe-screen.json"
            if args.instrument_screen
            else "opening-gap-bar-timeframe-diagnostic.json"
        )
        target = archive / name
        if _check(target, collection=True) != target:
            raise ValueError("Timeframe output contains a symlink")
        publish(target, report)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, yaml.YAMLError) as error:
        parser.error(str(error))
    for day, session in report["sessions"].items():
        for timeframe in (*TIMEFRAMES, "1Min_all_hours"):
            for feed, response in session[timeframe].items():
                print(day, timeframe, feed, json.dumps(response["symbols"], sort_keys=True))


if __name__ == "__main__":
    main()
