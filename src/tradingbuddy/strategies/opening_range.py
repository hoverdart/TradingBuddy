"""H1 completed-minute opening-range cross and signal-bar stop."""

from datetime import datetime
from decimal import Decimal

from buddycore.contracts import Bar
from tradingbuddy.features import MINUTE, complete_minutes


def opening_range_stop(
    minutes: dict[datetime, Bar], *, session_open: datetime, as_of: datetime
) -> Decimal | None:
    if as_of < session_open + 31 * MINUTE:
        return None
    opening = complete_minutes(minutes, session_open, 30)
    pair = complete_minutes(minutes, as_of - 2 * MINUTE, 2)
    if opening is None or pair is None:
        return None
    threshold = max(bar.high for bar in opening)
    previous, signal = pair
    return signal.low if previous.close <= threshold < signal.close else None
