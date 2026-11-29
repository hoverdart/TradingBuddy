"""Deterministic whole-share sizing for the offline cash-account baseline."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from buddycore.accounting import CashAccount, WholeShares
from buddycore.contracts import NonnegativeDecimal, PositiveDecimal

Fraction = Annotated[Decimal, Field(gt=0, le=1)]


class EntryLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    session_open_equity: PositiveDecimal
    notional_fraction: Fraction
    planned_loss_fraction: Fraction


class EntryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    shares: WholeShares
    entry_price: PositiveDecimal
    stop_price: PositiveDecimal
    estimated_entry_fees: NonnegativeDecimal
    estimated_round_trip_fees: NonnegativeDecimal


class EntrySizing(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    shares: int
    reason: str


def size_entry(account: CashAccount, request: EntryRequest, limits: EntryLimits) -> EntrySizing:
    if account.position is not None:
        return EntrySizing(shares=0, reason="open_position")
    distance = request.entry_price - request.stop_price
    if distance <= 0:
        return EntrySizing(shares=0, reason="invalid_stop")
    if request.estimated_round_trip_fees < request.estimated_entry_fees:
        return EntrySizing(shares=0, reason="inconsistent_fees")
    shares = max(
        0,
        min(
            request.shares,
            int((account.settled_cash - request.estimated_entry_fees) // request.entry_price),
            int(limits.session_open_equity * limits.notional_fraction // request.entry_price),
            int(
                (
                    limits.session_open_equity * limits.planned_loss_fraction
                    - request.estimated_round_trip_fees
                )
                // distance
            ),
        ),
    )
    reason = "approved" if shares == request.shares else "downsized" if shares else "budget"
    return EntrySizing(shares=shares, reason=reason)
