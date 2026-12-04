"""Compare official Nasdaq resumption schedules with historical SIP event coverage."""

import argparse
import json
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256 as hash_bytes
from pathlib import Path
from xml.etree import ElementTree

import pandas as pd
from check_sector_data_pilot import archived_pages, market_rows, usable_quote
from compare_delayed_sip_trades import SipTradeHistory
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.alpaca_trade_window import utc_timestamp
from tradingbuddy.research.registration import publish

ROOT = Path("data/quarantine/nasdaq-trade-halts-december-2026")
DAYS = tuple(date(2026, 12, day) for day in (1, 2, 3))
ENDPOINT = "https://www.nasdaqtrader.com/rss.aspx"
NS = {"ndaq": "http://www.nasdaqtrader.com/"}
FOLLOW_UP = pd.Timedelta(seconds=30)


@dataclass(frozen=True)
class HaltNotice:
    symbol: str
    market: str
    reason: str
    halt_at: pd.Timestamp
    quote_at: pd.Timestamp | None
    trade_at: pd.Timestamp | None


def eastern_timestamp(day, stamp):
    return (
        pd.Timestamp(f"{day.isoformat()} {''.join(stamp.split())}")
        .tz_localize("America/New_York")
        .tz_convert("UTC")
    )


def notices(raw: bytes, session: date):
    channel = ElementTree.fromstring(raw).find("channel")
    if channel is None:
        raise ValueError("Nasdaq halt RSS channel missing")
    items = channel.findall("item")
    count = channel.findtext("ndaq:numItems", namespaces=NS)
    if count is None or int(count) != len(items):
        raise ValueError("Nasdaq halt RSS count disagrees with the enclosed items")

    result = []
    for item in items:
        fields = {
            element.tag.split("}")[-1]: element.text
            for element in item
            if element.tag.startswith("{")
        }
        symbol = fields["IssueSymbol"]
        day = datetime.strptime(fields["HaltDate"], "%m/%d/%Y").date()
        if not symbol or day != session:
            raise ValueError("Unexpected Nasdaq halt symbol or date")
        reopened = fields["ResumptionDate"]
        reopen_day = datetime.strptime(reopened, "%m/%d/%Y").date() if reopened else None
        quote = fields["ResumptionQuoteTime"]
        trade = fields["ResumptionTradeTime"]
        if reopen_day is None and (quote or trade):
            raise ValueError("Nasdaq resumption time requires a date")
        result.append(
            HaltNotice(
                symbol,
                fields["Mkt"],
                fields["ReasonCode"],
                eastern_timestamp(day, fields["HaltTime"]),
                eastern_timestamp(reopen_day, quote) if quote else None,
                eastern_timestamp(reopen_day, trade) if trade else None,
            )
        )
    return result


def load_notices(root, session):
    path = root / f"{session}.xml"
    evidence = json.loads(safe_read(root / f"{session}.json"))
    raw = safe_read(path)
    if (
        evidence["endpoint"] != ENDPOINT
        or evidence["request"] != {"feed": "tradehalts", "haltdate": session.strftime("%m%d%Y")}
        or evidence["sha256"] != hash_bytes(raw).hexdigest()
    ):
        raise ValueError("Nasdaq halt RSS provenance disagrees")
    utc_timestamp(evidence["received_at_utc"])
    return notices(raw, session), evidence["sha256"]


def sample_halts(rows):
    return [
        row
        for row in rows
        if row.market == "Q"
        and row.reason == "T3"
        and row.quote_at is not None
        and row.trade_at is not None
        and row.halt_at <= row.quote_at < row.trade_at
    ]


def checked_archive(root, filename):
    path = root / filename
    if path.name != filename or _check(path, collection=True) != path:
        raise ValueError("Symlink in resumption data archive")
    return path


def compare_halt(row, root, clients):
    stop = row.trade_at + FOLLOW_UP
    params = {
        "symbols": row.symbol,
        "feed": "sip",
        "sort": "asc",
        "asof": "-",
        "limit": 10000,
        "start": row.quote_at.isoformat(),
        "end": (stop - pd.Timedelta(nanoseconds=1)).isoformat(),
    }
    halt_stamp = row.halt_at.strftime("%Y%m%dT%H%M%S%fZ")
    evidence, source_hashes = {}, {}
    for kind, client in clients.items():
        path = checked_archive(root, f"{row.symbol}-{halt_stamp}-{kind}.json")
        pages = list(archived_pages(path, kind, params, client))
        source_hashes[path.name] = sha256(path)
        rows = market_rows(pages, kind, symbols=(row.symbol,))[row.symbol]
        if any(not row.quote_at <= stamp < stop for stamp, _ in rows):
            raise ValueError("SIP event outside the requested resumption window")
        evidence[kind] = rows
    quotes, trades = evidence["quotes"], evidence["trades"]
    prior_quotes = [(stamp, quote) for stamp, quote in quotes if stamp < row.trade_at]
    prior_trades = sum(stamp < row.trade_at for stamp, _ in trades)
    first_trade = min((stamp for stamp, _ in trades if stamp >= row.trade_at), default=None)
    return {
        "symbol": row.symbol,
        "halt_event_time_utc": row.halt_at.isoformat(),
        "scheduled_quote_time_utc": row.quote_at.isoformat(),
        "scheduled_trade_time_utc": row.trade_at.isoformat(),
        "quotes_before_scheduled_trade": len(prior_quotes),
        "usable_quotes_before_scheduled_trade": sum(
            usable_quote(quote) for _, quote in prior_quotes
        ),
        "trade_reports_before_scheduled_trade": prior_trades,
        "quotes_in_first_30_seconds_after_scheduled_trade": len(quotes) - len(prior_quotes),
        "trade_reports_in_first_30_seconds_after_scheduled_trade": len(trades) - prior_trades,
        "first_trade_report_at_or_after_scheduled_trade": first_trade.isoformat()
        if first_trade is not None
        else None,
        "archive_hashes": source_hashes,
    }


def audit(root, clients):
    rss = {}
    cases = []
    for day in DAYS:
        rows, digest = load_notices(root, day)
        rss[day.isoformat()] = {
            "notice_count": len(rows),
            "spy_or_xlf_notice_count": sum(row.symbol in {"SPY", "XLF"} for row in rows),
            "luld_quote_time_earlier_than_halt_count": sum(
                row.reason in {"M", "LUDP"}
                and row.quote_at is not None
                and row.quote_at < row.halt_at
                for row in rows
            ),
            "sha256": digest,
        }
        cases.extend(compare_halt(row, root, clients) for row in sample_halts(rows))
    return {
        "scope": "scheduled_resumption_and_historical_sip_coverage",
        "rss_days": rss,
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        credentials = Credentials.from_environment() if args.fetch else None
        clients = {
            "quotes": HistoricalClient(credentials) if credentials else None,
            "trades": SipTradeHistory(credentials) if credentials else None,
        }
        root = _check(ROOT, collection=True)
        report = audit(root, clients)
        publish(checked_archive(root, "resumption-coverage.json"), report)
    except (
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        ElementTree.ParseError,
    ) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
