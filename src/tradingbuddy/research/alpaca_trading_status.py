"""Apply independently received Alpaca trading-status evidence to an offline gate."""

from collections.abc import Iterable
from datetime import date, timedelta

import pandas as pd

from buddycore.halt import HaltJournal, HealthSample, Readiness
from tradingbuddy.research.alpaca_status_projection import (
    CTA_ACTIONS,
    CTA_INFORMATION,
    UTP_ACTIONS,
    StatusReceipt,
    TradingStatus,
    classify_status,
    exchange_status_for_readiness,
    visible_trading_status,
)

__all__ = [
    "CTA_ACTIONS",
    "CTA_INFORMATION",
    "UTP_ACTIONS",
    "StatusReceipt",
    "TradingStatus",
    "check_exchange_status",
    "classify_status",
    "exchange_status_for_readiness",
    "visible_trading_status",
]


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
    status = exchange_status_for_readiness(
        receipts,
        feed=feed,
        symbol=symbol,
        session=session,
        subscribed_at=subscribed_at,
        as_of=pd.Timestamp(sample.at),
    )
    blocker = None if status.state == "resumed" else status.state
    return journal.check(
        decision_id,
        sample,
        max_data_age=max_data_age,
        max_heartbeat_age=max_heartbeat_age,
        operator_halt=operator_halt,
        exchange_blocker=blocker,
    )
