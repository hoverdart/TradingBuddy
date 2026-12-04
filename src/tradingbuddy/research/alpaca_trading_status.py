"""Apply independently received Alpaca trading-status evidence to an offline gate."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import pandas as pd

from buddycore.halt import HaltJournal, HealthSample, Readiness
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


def classify_status(tape: str, code: str) -> str | None:
    if tape in {"A", "B"}:
        if code in CTA_INFORMATION:
            return None
        return CTA_ACTIONS.get(code, "unrecognized_exchange_status")
    if tape in {"C", "O"}:
        return UTP_ACTIONS.get(code, "unrecognized_exchange_status")
    return "unrecognized_exchange_status"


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
            actions.setdefault(event, set()).add(state)
    if not actions:
        return TradingStatus("exchange_status_unverified")
    newest = max(actions)
    states = actions[newest]
    return TradingStatus(states.pop() if len(states) == 1 else "exchange_status_conflict", newest)


def check_exchange_status(
    journal: HaltJournal,
    decision_id: str,
    sample: HealthSample,
    receipts: Iterable[StatusReceipt],
    *,
    feed: str,
    symbol: str,
    session: date,
    subscribed_at: pd.Timestamp,
    max_data_age: timedelta,
    max_heartbeat_age: timedelta,
    operator_halt: bool = False,
) -> Readiness:
    """Journal an offline decision when exchange eligibility is required."""
    try:
        status = visible_trading_status(
            receipts,
            feed=feed,
            symbol=symbol,
            session=session,
            subscribed_at=subscribed_at,
            as_of=pd.Timestamp(sample.at),
        )
        if feed == "delayed_sip":
            blocker = "delayed_exchange_status"
        else:
            blocker = None if status.state == "resumed" else status.state
    except (KeyError, TypeError, ValueError):
        blocker = "invalid_exchange_status_evidence"
    return journal.check(
        decision_id,
        sample,
        max_data_age=max_data_age,
        max_heartbeat_age=max_heartbeat_age,
        operator_halt=operator_halt,
        exchange_blocker=blocker,
    )
