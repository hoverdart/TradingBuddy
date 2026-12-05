"""Inputs to whole-share sizing for the offline minute replay and its verifier."""

from datetime import datetime
from decimal import Decimal

from buddycore.accounting import CashAccount
from buddycore.contracts import Bar
from buddycore.risk import EntryLimits, EntryRequest
from tradingbuddy.strategies.entry_rule_trace import EntryRuleTrace, rule_result
from tradingbuddy.strategies.mandate import Arm, control_stop, sell_fee
from tradingbuddy.strategies.replay import Hypothesis, entry_minute, strategy_stop

STARTING_CASH = Decimal(1000)


def replay_entry_stop(
    arm: Arm,
    hypothesis: Hypothesis,
    minutes: dict[datetime, Bar],
    *,
    opening: datetime,
    closing: datetime,
    cutoff: datetime,
    trace: EntryRuleTrace | None = None,
) -> Decimal | None:
    if arm == "strategy":
        if entry_minute(opening, closing, cutoff):
            return strategy_stop(hypothesis, minutes, opening=opening, cutoff=cutoff, trace=trace)
        return rule_result(trace, "outside_entry_window")
    stop = control_stop(arm, hypothesis, minutes, cutoff=cutoff, opening=opening, closing=closing)
    return rule_result(
        trace, "control_selected" if stop is not None else "control_conditions_not_met", stop
    )


def mandate_entry_limits(equity: Decimal) -> EntryLimits:
    return EntryLimits(
        session_open_equity=equity, notional_fraction="0.30", planned_loss_fraction="0.002"
    )


def replay_entry_request(
    account: CashAccount, cap: Decimal, stop: Decimal, *, fixture_fee: Decimal | None = None
) -> EntryRequest:
    shares = max(1, int(account.settled_cash // cap))
    return EntryRequest(
        shares=shares,
        entry_price=cap,
        stop_price=stop,
        estimated_entry_fees=fixture_fee if fixture_fee is not None else Decimal(0),
        estimated_round_trip_fees=sell_fee(cap, shares) if fixture_fee is None else 2 * fixture_fee,
    )
