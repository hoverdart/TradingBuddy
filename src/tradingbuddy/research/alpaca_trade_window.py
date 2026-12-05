"""Reconstruct a Tape B trade window from messages received by a cutoff."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

PRICE_AND_VOLUME = frozenset(" EFKLOTX56")
VOLUME_ONLY = frozenset("BCHINPRUVZ47")
NO_BAR_UPDATE = frozenset("MQ9")
TAPE_B = PRICE_AND_VOLUME | VOLUME_ONLY | NO_BAR_UPDATE
FEEDS = frozenset({"sip", "iex", "delayed_sip"})
DELAYED_SIP_LAG = timedelta(minutes=15)
NEW_YORK = "America/New_York"


def tape_b_updates(tape: str, conditions: list[str] | tuple[str, ...]) -> tuple[bool, bool]:
    """Return eligibility for the minute bar's reported volume and VWAP volume."""
    if (
        tape != "B"
        or not isinstance(conditions, (list, tuple))
        or not conditions
        or any(not isinstance(code, str) or code not in TAPE_B for code in conditions)
    ):
        raise ValueError("Unsupported Tape B trade conditions")
    volume = NO_BAR_UPDATE.isdisjoint(conditions)
    return volume, volume and VOLUME_ONLY.isdisjoint(conditions)


def utc_timestamp(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tz is None:
        raise ValueError("A timezone-aware trade timestamp is required")
    return stamp.tz_convert("UTC")


@dataclass(frozen=True)
class TradeReceipt:
    feed: str
    available_at: pd.Timestamp
    message: Mapping[str, Any]


@dataclass(frozen=True)
class TradeTerms:
    price: Decimal
    shares: int
    conditions: tuple[str, ...]


@dataclass(frozen=True)
class WindowTrade:
    venue: str
    trade_id: int
    original_trade_id: int
    event_at: pd.Timestamp
    version_at: pd.Timestamp
    terms: TradeTerms
    available_at: pd.Timestamp | None = None


@dataclass(frozen=True)
class TradeWindow:
    feed: str
    symbol: str
    session_date: date
    start: pd.Timestamp
    end: pd.Timestamp
    as_of: pd.Timestamp
    trades: tuple[WindowTrade, ...]
    opening_trade_versions: tuple[WindowTrade, ...]

    @property
    def vwap(self) -> Decimal | None:
        return trade_vwap(self.trades).price


@dataclass(frozen=True)
class TradeVwap:
    price: Decimal | None
    eligible_shares: int


def trade_vwap(trades: Iterable[WindowTrade]) -> TradeVwap:
    eligible = [trade.terms for trade in trades if tape_b_updates("B", trade.terms.conditions)[1]]
    shares = sum(term.shares for term in eligible)
    value = sum((term.price * term.shares for term in eligible), Decimal(0))
    return TradeVwap(value / shares if shares else None, shares)


def trade_amounts(message, *, prefix="") -> tuple[Decimal, int]:
    shares = message[prefix + "s"]
    try:
        price = Decimal(str(message[prefix + "p"]))
    except InvalidOperation:
        raise ValueError("Invalid trade price") from None
    if not price.is_finite() or price <= 0 or type(shares) is not int or shares < 0:
        raise ValueError("Invalid trade price or size")
    return price, shares


def trade_terms(message, *, prefix="") -> TradeTerms:
    conditions = message[prefix + "c"]
    tape_b_updates(message["z"], conditions)
    price, shares = trade_amounts(message, prefix=prefix)
    return TradeTerms(price, shares, tuple(conditions))


def trade_id(message, field):
    value = message[field]
    if type(value) is not int or value < 0:
        raise ValueError("Invalid trade identifier")
    return value


def project_trade_window(
    receipts: Iterable[TradeReceipt],
    *,
    feed: str,
    symbol: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    as_of: pd.Timestamp,
) -> TradeWindow:
    """Fold a chronological receipt stream for one feed, symbol and New York trading date."""
    start, end, cutoff = map(utc_timestamp, (start, end, as_of))
    day = start.tz_convert(NEW_YORK).date()
    if (
        feed not in FEEDS
        or not symbol
        or not start < end <= cutoff
        or end.tz_convert(NEW_YORK).date() != day
    ):
        raise ValueError("Expected one completed window on a single feed and New York date")

    active = {}
    opening_versions = []
    used_ids = set()
    seen = {}
    previous = None
    for receipt in receipts:
        arrived = utc_timestamp(receipt.available_at)
        if arrived > cutoff:
            break
        if previous is not None and arrived < previous:
            raise ValueError("Trade receipts are out of arrival order")
        previous = arrived
        message = receipt.message
        kind = message["T"]
        venue = message["x"]
        stamp = utc_timestamp(message["t"])
        if (
            receipt.feed != feed
            or message["S"] != symbol
            or message["z"] != "B"
            or not isinstance(venue, str)
            or not venue
            or (feed == "iex" and venue != "V")
            or stamp > arrived
            or stamp.tz_convert(NEW_YORK).date() != day
            or kind not in {"t", "c", "x"}
        ):
            raise ValueError("Trade receipt disagrees with feed, symbol, event timing, or session")

        identifier = trade_id(message, "oi" if kind == "c" else "i")
        key = (venue, identifier)
        message_key = (kind, key, stamp if kind == "c" else None)
        if message_key in seen:
            if seen[message_key] != message:
                raise ValueError("Conflicting duplicate trade message")
            continue
        seen[message_key] = message

        if kind == "t":
            if key in used_ids:
                raise ValueError("Trade identifier was previously assigned")
            trade = WindowTrade(
                venue,
                identifier,
                identifier,
                stamp,
                stamp,
                trade_terms(message),
                available_at=arrived,
            )
            active[key] = trade
            if start <= stamp < end and "O" in trade.terms.conditions:
                opening_versions.append(trade)
            used_ids.add(key)
            continue

        original = active.get(key)
        if original is None or stamp < original.version_at:
            raise ValueError("Trade revision has no matching original receipt")
        if kind == "x":
            if message["a"] not in {"C", "E"} or trade_amounts(message) != (
                original.terms.price,
                original.terms.shares,
            ):
                raise ValueError("Trade cancellation disagrees with original terms")
            del active[key]
            continue

        corrected_id = trade_id(message, "ci")
        corrected_key = (venue, corrected_id)
        if trade_terms(message, prefix="o") != original.terms or (
            corrected_key != key and corrected_key in used_ids
        ):
            raise ValueError(
                "Trade correction disagrees with original terms or reuses an identifier"
            )
        del active[key]
        correction = replace(
            original,
            trade_id=corrected_id,
            version_at=stamp,
            terms=trade_terms(message, prefix="c"),
            available_at=arrived,
        )
        active[corrected_key] = correction
        if start <= correction.event_at < end and "O" in correction.terms.conditions:
            opening_versions.append(correction)
        used_ids.add(corrected_key)

    trades = sorted(active.values(), key=lambda row: (row.event_at, row.venue, row.trade_id))
    visible = tuple(trade for trade in trades if start <= trade.event_at < end)
    return TradeWindow(feed, symbol, day, start, end, cutoff, visible, tuple(opening_versions))
