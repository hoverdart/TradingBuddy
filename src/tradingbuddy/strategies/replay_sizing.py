"""Inputs to whole-share sizing for the offline minute replay and its verifier."""

from decimal import Decimal

from buddycore.accounting import CashAccount
from buddycore.risk import EntryLimits, EntryRequest
from tradingbuddy.strategies.mandate import sell_fee

STARTING_CASH = Decimal(1000)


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
