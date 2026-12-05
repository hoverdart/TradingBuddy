"""Check SOXX's missing SIP minutes against later same-feed Tape C trades."""

import argparse
import json
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_iex_dst_bar_coverage import ARCHIVE, DIAGNOSTIC, approved_calendar, transition_cases
from audit_iex_gap_bar_timeframes import bar_coverage, eastern_day_bounds
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_response_bytes, decode_archived_pages, market_rows
from compare_delayed_sip_trades import SipTradeHistory, history_request
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.research.alpaca_trade_window import NO_BAR_UPDATE, trade_amounts, utc_timestamp
from tradingbuddy.research.registration import publish

SYMBOL = "SOXX"
OUTPUT = "soxx-sip-minute-gaps-v1"
SOURCE_SHA256 = "d43bc3385efbd62b395babe4fe0ede4b248f207b350a0b79d6b694b90c62e1c0"
TRANSITION = "2024-11-04"

# See https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated.
PRICE_AND_VOLUME = frozenset("@ABDFKLOTXY56")
VOLUME_ONLY = frozenset("CGHINPRUVWZ47")
KNOWN = PRICE_AND_VOLUME | VOLUME_ONLY | NO_BAR_UPDATE


def classify_trade(trade):
    conditions = trade.get("c")
    if (
        trade.get("z") != "C"
        or not isinstance(conditions, list)
        or not conditions
        or any(not isinstance(code, str) or code not in KNOWN for code in conditions)
    ):
        return "conditions_unresolved"
    _, shares = trade_amounts(trade)
    if not shares:
        return "zero_size"
    if not NO_BAR_UPDATE.isdisjoint(conditions):
        return "no_bar_update"
    if not VOLUME_ONLY.isdisjoint(conditions):
        return "volume_only"
    return "price_and_volume"


def minute_trades(rows, start, end):
    grouped = defaultdict(Counter)
    previous = start
    for stamp, trade in rows:
        if not previous <= stamp < end:
            raise ValueError("Historical SIP trades are unordered or outside the session")
        grouped[stamp.floor("min")][classify_trade(trade)] += 1
        previous = stamp
    return grouped


def minute_status(counts):
    if not counts:
        return "no_trade_records"
    if counts["price_and_volume"]:
        return "price_eligible_trade_present"
    if counts["conditions_unresolved"]:
        return "trade_conditions_unresolved"
    return "no_price_eligible_trades"


def read_rows(raw, path, kind, request, end):
    capture = json.loads(raw)
    pages = decode_archived_pages(capture, path.name, kind, request, parse_float=Decimal)
    rows = market_rows(pages, kind, symbols=request["symbols"].split(","))[SYMBOL]
    clocks = [utc_timestamp(page["retrieved_at_utc"]) for page in capture["pages"]]
    if clocks != sorted(clocks) or not end <= clocks[0] <= clocks[-1] <= pd.Timestamp.now(tz="UTC"):
        raise ValueError("Historical SIP receipt clocks are outside the comparison window")
    return rows, [clock.isoformat() for clock in clocks]


def inspect_session(session, source, archive, client):
    day = session.Index.date().isoformat()
    start, end = session.open, session.close
    expected = pd.date_range(start, end, freq="min", inclusive="left")
    if (day, start.isoformat(), end.isoformat(), len(expected)) != (
        source["session_date_et"],
        source["regular_open_utc"],
        source["regular_close_utc"],
        source["expected_regular_minutes"],
    ):
        raise ValueError("Clock-transition receipt does not match the approved session")

    bar_source = source["1Min_all_hours"]["sip"]
    bar_path = checked_path(archive / DIAGNOSTIC / day / "1Min-all-hours-sip.json")
    bar_raw = bar_path.read_bytes()
    bar_hash = sha256(bar_raw).hexdigest()
    if bar_hash != bar_source["archive_sha256"]:
        raise ValueError("Changed clock-transition SIP bar receipt")
    bar_start, bar_end = eastern_day_bounds(day)
    bars, clocks = read_rows(bar_raw, bar_path, "bars", bar_source["request"], bar_end)
    bar_coverage(bars, pd.date_range(bar_start, bar_end, freq="min", inclusive="left"))
    regular = {stamp: row["v"] for stamp, row in bars if start <= stamp < end}
    with_volume = {stamp for stamp, volume in regular.items() if volume > 0}
    if clocks != bar_source["page_receipts_utc"] or bar_source["symbols"][SYMBOL][
        "session_segments"
    ]["regular"] != {"records": len(regular), "positive_volume_bars": len(with_volume)}:
        raise ValueError("SOXX bars do not reproduce the source coverage receipt")

    trade_path = checked_path(archive / OUTPUT / day / "regular-sip-trades.json")
    request = history_request(start, end) | {"symbols": SYMBOL}
    raw = archived_response_bytes(trade_path, "trades", request, client)
    trades, clocks = read_rows(raw, trade_path, "trades", request, end)
    by_minute = minute_trades(trades, start, end)
    comparison = {name: Counter() for name in ("positive_volume", "zero_volume", "absent")}
    gaps = []
    for stamp in expected:
        bar_status = "positive_volume" if stamp in with_volume else "absent"
        if bar_status == "absent" and stamp in regular:
            bar_status = "zero_volume"
        counts = by_minute.get(stamp, Counter())
        status = minute_status(counts)
        comparison[bar_status][status] += 1
        if bar_status != "positive_volume":
            gaps.append(
                {"minute_utc": stamp.isoformat(), "bar": bar_status, "trades": dict(counts)}
            )
    return {
        "regular_open_utc": start.isoformat(),
        "regular_close_utc": end.isoformat(),
        "trade_request": request,
        "trade_archive_sha256": sha256(raw).hexdigest(),
        "trade_page_receipts_utc": clocks,
        "trade_records": len(trades),
        "bar_archive_sha256": bar_hash,
        "minute_comparison": comparison,
        "non_positive_bar_minutes": gaps,
    }


def audit(repo, archive, client=None):
    source_raw = checked_path(archive / DIAGNOSTIC / "coverage.json").read_bytes()
    if sha256(source_raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("Changed clock-transition coverage receipt")
    source = json.loads(source_raw)
    calendar, config_hash = approved_calendar(repo)
    if source["experiment_config_sha256"] != config_hash:
        raise ValueError("Coverage receipt used a different approved calendar")
    cases = source["transitions"][TRANSITION]
    sessions = transition_cases(calendar)[TRANSITION]
    comparison = {
        session.Index.date().isoformat(): inspect_session(session, cases[position], archive, client)
        for position, session in sessions.items()
    }
    return {
        "scope": "historical_soxx_sip_minute_coverage_only",
        "symbol": SYMBOL,
        "feed": "sip",
        "source_coverage_sha256": SOURCE_SHA256,
        "experiment_config_sha256": config_hash,
        "sessions_et": comparison,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect absent SIP trade receipts")
    args = parser.parse_args()
    try:
        archive = checked_path(_check(args.root, collection=True) / ARCHIVE)
        repo = Path(__file__).resolve().parents[1]
        client = SipTradeHistory(Credentials.from_environment()) if args.fetch else None
        report = audit(repo, archive, client)
        publish(checked_path(archive / OUTPUT / "coverage.json"), report)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
