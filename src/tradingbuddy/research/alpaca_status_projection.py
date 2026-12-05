"""Reconstruct the exchange status visible from Alpaca receipts at a cutoff."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from tradingbuddy.research.alpaca_trade_window import FEEDS, NEW_YORK, utc_timestamp

# Alpaca's CTA/UTP status schema. LULD notices without an explicit resume
# are conservatively blocked in this rehearsal.
CTA_ACTIONS = {"2": "exchange_halt", "3": "resumed", "F": "exchange_limit_status"}
CTA_INFORMATION = frozenset("56789ACDE")
UTP_ACTIONS = {"H": "exchange_halt", "P": "exchange_halt", "Q": "quotation_only", "T": "resumed"}


@dataclass(frozen=True)
class StatusReceipt:
    feed: str
    available_at: pd.Timestamp
    message: Mapping[str, Any]


@dataclass(frozen=True)
class TradingStatus:
    state: str
    event_at: pd.Timestamp | None = None
    available_at: pd.Timestamp | None = None


def classify_status(tape: str, code: str) -> str | None:
    if tape in {"A", "B"}:
        if code in CTA_INFORMATION:
            return None
        return CTA_ACTIONS.get(code, "unrecognized_exchange_status")
    if tape in {"C", "O"}:
        return UTP_ACTIONS.get(code, "unrecognized_exchange_status")
    return "unrecognized_exchange_status"


def _visible_actions(
    receipts: Iterable[StatusReceipt],
    *,
    feed: str,
    symbol: str,
    session: date,
    subscribed_at: pd.Timestamp,
    as_of: pd.Timestamp,
) -> dict[pd.Timestamp, dict[str, pd.Timestamp]]:
    cutoff, subscription = map(utc_timestamp, (as_of, subscribed_at))
    if (
        feed not in FEEDS
        or not symbol
        or subscription > cutoff
        or cutoff.tz_convert(NEW_YORK).date() != session
    ):
        raise ValueError("Trading-status scope disagrees with the cutoff")
    actions = {}
    for receipt in receipts:
        received = utc_timestamp(receipt.available_at)
        if not subscription <= received <= cutoff:
            continue
        message = receipt.message
        event = utc_timestamp(message["t"])
        if (
            receipt.feed != feed
            or message.get("T") != "s"
            or message.get("S") != symbol
            or event.tz_convert(NEW_YORK).date() != session
            or received < event
            or not isinstance(message.get("z"), str)
            or not isinstance(message.get("sc"), str)
        ):
            raise ValueError("Invalid or out-of-scope Alpaca status receipt")
        state = classify_status(message["z"], message["sc"])
        if state is not None:
            recorded = actions.setdefault(event, {})
            recorded[state] = min(recorded.get(state, received), received)
    return actions


def visible_trading_status(
    receipts: Iterable[StatusReceipt],
    *,
    feed: str,
    symbol: str,
    session: date,
    subscribed_at: pd.Timestamp,
    as_of: pd.Timestamp,
) -> TradingStatus:
    """Use the latest exchange event among receipts visible at the cutoff."""
    actions = _visible_actions(
        receipts,
        feed=feed,
        symbol=symbol,
        session=session,
        subscribed_at=subscribed_at,
        as_of=as_of,
    )
    if not actions:
        return TradingStatus("exchange_status_unverified")
    newest = max(actions)
    states = actions[newest]
    if len(states) == 1:
        state, received = next(iter(states.items()))
        return TradingStatus(state, newest, received)
    return TradingStatus("exchange_status_conflict", newest, max(states.values()))


def visible_resume_after_halt(
    receipts: Iterable[StatusReceipt],
    *,
    feed: str,
    symbol: str,
    session: date,
    subscribed_at: pd.Timestamp,
    as_of: pd.Timestamp,
) -> TradingStatus | None:
    """Find a confirmed halt-to-trading transition for the current trading interval."""
    actions = _visible_actions(
        receipts,
        feed=feed,
        symbol=symbol,
        session=session,
        subscribed_at=subscribed_at,
        as_of=as_of,
    )
    if feed == "delayed_sip":
        return None
    halt_received, result = None, None
    for event, states in sorted(actions.items()):
        if len(states) != 1:
            halt_received, result = None, None
            continue
        state, received = next(iter(states.items()))
        if state == "resumed":
            if halt_received is not None:
                result = TradingStatus(state, event, max(halt_received, received))
                halt_received = None
            continue

        result = None
        if state == "exchange_halt":
            halt_received = received
        elif state not in {"quotation_only", "exchange_limit_status"}:
            halt_received = None
    return result


def exchange_status_for_readiness(
    receipts: Iterable[StatusReceipt],
    *,
    feed: str,
    symbol: str,
    session: date,
    subscribed_at: pd.Timestamp,
    as_of: pd.Timestamp,
) -> TradingStatus:
    try:
        status = visible_trading_status(
            receipts,
            feed=feed,
            symbol=symbol,
            session=session,
            subscribed_at=subscribed_at,
            as_of=as_of,
        )
    except (KeyError, TypeError, ValueError):
        return TradingStatus("invalid_exchange_status_evidence")
    return TradingStatus("delayed_exchange_status") if feed == "delayed_sip" else status
