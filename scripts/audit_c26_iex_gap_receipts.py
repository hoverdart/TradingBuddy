"""Requery exact missing IEX minutes from the verified C26 through C28 coverage archives."""

import json
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp

import pandas as pd
from audit_iex_gap_screen_trades import opening_venue_counts
from audit_iex_opening_bar_versions import bar_fields, historical_request
from audit_iex_opening_gap_trades import MINUTE, minute_parameters, read_pages
from compare_delayed_sip_trades import StockTradeHistory
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient

GAP_REPORTS = {
    "c26_2025_historical_iex_opening_coverage": (
        "c26_2025_historical_iex_opening_gap_recheck",
        "opening_coverage",
        1,
    ),
    "c27_historical_iex_release_window_coverage": (
        "c27_historical_iex_release_window_gap_recheck",
        "release_window_coverage",
        0,
    ),
    "c28_historical_iex_release_window_coverage": (
        "c28_historical_iex_release_window_gap_recheck",
        "release_window_coverage",
        0,
    ),
}


class IexTradeHistory(StockTradeHistory):
    feed = "iex"


def gap_targets(source, first_minute):
    for label, row in sorted(source["coverage"].items()):
        if row["status"] != "verified_history":
            continue
        start, end = (pd.Timestamp(row["request"][bound]) for bound in ("start", "end"))
        for symbol, missing in sorted(row["missing_minute_numbers_by_symbol"].items()):
            for number in missing:
                minute = start + (number - first_minute) * MINUTE
                if not start <= minute <= end:
                    raise ValueError("IEX gap falls outside the original request")
                yield label, symbol, number, minute


def check_minute(folder, symbol, minute, clients):
    trades_request = minute_parameters(symbol, minute)
    trades, trade_receipt = read_pages(
        checked(folder / "trades.json"), "trades", trades_request, clients["trades"]
    )
    conditions = opening_venue_counts(trades, minute, "iex")
    bar_request = historical_request(minute, symbols=(symbol,), minutes=1)
    bars, bar_receipt = read_pages(
        checked(folder / "bars.json"), "bars", bar_request, clients["bars"]
    )
    if len(bars) > 1 or any(at != minute for at, _ in bars):
        raise ValueError("Unexpected bar in the exact-minute recheck")
    if bars:
        fields = bar_fields(*bars[0])
        bar_status = "positive_volume" if fields["volume"] > 0 else "zero_volume"
    else:
        bar_status = "missing"
    return {
        "minute_utc": minute.isoformat(),
        "trade_request": trades_request,
        "trade_receipt": trade_receipt,
        "trade_counts": conditions,
        "trade_condition_sets": [
            {"codes": list(codes), "records": count}
            for codes, count in sorted(
                Counter(tuple(sorted(trade["c"])) for _, trade in trades).items()
            )
        ],
        "bar_request": bar_request,
        "bar_receipt": bar_receipt,
        "bar_status": bar_status,
    }


def audit(folder, source, clients, transport):
    scope = source.get("scope")
    if (
        source["status"] != "verified_archive"
        or source["feed"] != "iex"
        or scope not in GAP_REPORTS
    ):
        raise ValueError("Use a verified IEX coverage archive for C26, C27, or C28")
    report_scope, source_key, first_minute = GAP_REPORTS[scope]
    cutoff = stamp(source["available_at_utc"])
    last = cutoff
    rows = []
    for label, symbol, number, minute in gap_targets(source, first_minute):
        target = checked(folder / label / f"{number:02d}" / symbol)
        row = check_minute(target, symbol, minute, clients)
        for kind in ("trade_receipt", "bar_receipt"):
            clocks = [stamp(item) for item in row[kind]["historical_page_receipts_utc"]]
            if clocks[0] <= cutoff or clocks[0] < last:
                raise ValueError("IEX gap recheck clock precedes its source or prior request")
            last = clocks[-1]
        rows.append({"session_date_et": label, "symbol": symbol, "minute_number": number, **row})
    return {
        "scope": report_scope,
        f"{source_key}_sha256": source["report_sha256"],
        f"{source_key}_available_at_utc": source["available_at_utc"],
        "last_source_received_at_utc": last.isoformat(),
        "requests_version": transport,
        "windows": rows,
        "bar_status_counts": dict(Counter(row["bar_status"] for row in rows)),
        "trade_status_counts": dict(
            Counter(row["trade_counts"]["iex_venue_trade_status"] for row in rows)
        ),
    }


def collect(parent, source):
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(mkdtemp(dir=parent))
    credentials = Credentials.from_environment()
    clients = {
        "bars": HistoricalReceiptClient(credentials),
        "trades": IexTradeHistory(credentials),
    }
    report = audit(folder, source, clients, version("requests"))
    path = checked(folder / "gap-coverage.json")
    publish_timed_report(path, report)
    return verify(folder, source, read_timed_report(path, now_utc()))


def verify(folder, source, publication):
    raw, available = publication
    report = json.loads(raw)
    transport = report["requests_version"]
    if not transport or stamp(report["last_source_received_at_utc"]) > available:
        raise ValueError("IEX gap report has invalid transport metadata or publication time")
    if report != audit(folder, source, {"bars": None, "trades": None}, transport):
        raise ValueError("IEX gap report disagrees with its receipts")
    return {
        **report,
        "status": "verified_archive",
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
    }
