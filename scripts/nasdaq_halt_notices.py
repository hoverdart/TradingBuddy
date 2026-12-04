"""Decode public Nasdaq halt notices while preserving scheduled timestamps."""

from dataclasses import dataclass
from datetime import date, datetime
from xml.etree import ElementTree

import pandas as pd

ENDPOINT = "https://www.nasdaqtrader.com/rss.aspx"
NS = {"ndaq": "http://www.nasdaqtrader.com/"}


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


def notices(raw: bytes, session: date | None = None):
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
        if not symbol or (session is not None and day != session):
            raise ValueError("Unexpected Nasdaq halt symbol or date")
        markets = {fields[name] for name in ("Mkt", "Market") if fields.get(name)}
        if len(markets) != 1:
            raise ValueError("Nasdaq halt notice is missing a consistent listing market")
        (market,) = markets
        reopened = fields["ResumptionDate"]
        reopen_day = datetime.strptime(reopened, "%m/%d/%Y").date() if reopened else None
        quote = fields["ResumptionQuoteTime"]
        trade = fields["ResumptionTradeTime"]
        if reopen_day is None and (quote or trade):
            raise ValueError("Nasdaq resumption time requires a date")
        result.append(
            HaltNotice(
                symbol,
                market,
                fields["ReasonCode"],
                eastern_timestamp(day, fields["HaltTime"]),
                eastern_timestamp(reopen_day, quote) if quote else None,
                eastern_timestamp(reopen_day, trade) if trade else None,
            )
        )
    return result
