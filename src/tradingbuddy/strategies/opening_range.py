"""H1 completed-minute opening-range cross and signal-bar stop."""

from datetime import datetime
from decimal import Decimal

from buddycore.contracts import Bar
from tradingbuddy.features import MINUTE, complete_minutes
from tradingbuddy.strategies.entry_rule_trace import EntryRuleTrace, rule_result


def opening_range_stop(
    minutes: dict[datetime, Bar],
    *,
    session_open: datetime,
    as_of: datetime,
    trace: EntryRuleTrace | None = None,
) -> Decimal | None:
    if as_of < session_open + 31 * MINUTE:
        return rule_result(trace, "opening_range_cross_not_yet_eligible", required_minutes=31)
    opening = complete_minutes(minutes, session_open, 30)
    pair = complete_minutes(minutes, as_of - 2 * MINUTE, 2)
    if opening is None:
        return rule_result(trace, "opening_range_missing_minute")
    if pair is None:
        return rule_result(trace, "crossing_pair_missing_minute")
    threshold = max(bar.high for bar in opening)
    previous, signal = pair
    crossed = previous.close <= threshold < signal.close
    return rule_result(
        trace,
        "opening_range_crossed" if crossed else "opening_range_not_crossed",
        signal.low if crossed else None,
        opening_range_high=threshold,
        previous_close=previous.close,
        signal_close=signal.close,
    )
