"""Immutable cash-account balances for deterministic offline replay."""

from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from buddycore.contracts import NonnegativeDecimal

WholeShares = Annotated[int, Field(strict=True, gt=0)]


class CashCredit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    settles_on: date
    amount: NonnegativeDecimal


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    shares: WholeShares


class CashAccount(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    session_date: date
    settled_cash: NonnegativeDecimal
    pending: tuple[CashCredit, ...] = ()
    position: Position | None = None

    def advance(self, session_date: date) -> "CashAccount":
        if session_date < self.session_date:
            raise ValueError("cannot move settlement backward")
        due = sum(credit.amount for credit in self.pending if credit.settles_on <= session_date)
        return CashAccount(
            session_date=session_date,
            settled_cash=self.settled_cash + due,
            pending=tuple(credit for credit in self.pending if credit.settles_on > session_date),
            position=self.position,
        )

    def buy(self, symbol: str, shares: int, price: Decimal, fees: Decimal) -> "CashAccount":
        position = Position(symbol=symbol, shares=shares)
        if (
            not price.is_finite()
            or not fees.is_finite()
            or price <= 0
            or fees < 0
            or self.position is not None
            or price * shares + fees > self.settled_cash
        ):
            raise ValueError("entry violates position or settled cash limits")
        return CashAccount(
            session_date=self.session_date,
            settled_cash=self.settled_cash - price * shares - fees,
            pending=self.pending,
            position=position,
        )

    def sell(
        self, symbol: str, shares: int, price: Decimal, fees: Decimal, settles_on: date
    ) -> "CashAccount":
        sale = Position(symbol=symbol, shares=shares)
        position = self.position
        if position is None or position.symbol != sale.symbol or shares > position.shares:
            raise ValueError("sale exceeds the held position")
        if (
            not price.is_finite()
            or not fees.is_finite()
            or price <= 0
            or fees < 0
            or settles_on <= self.session_date
        ):
            raise ValueError("invalid price, fees, or settlement date")
        remaining = position.shares - shares
        return CashAccount(
            session_date=self.session_date,
            settled_cash=self.settled_cash,
            pending=(
                *self.pending,
                CashCredit(settles_on=settles_on, amount=price * shares - fees),
            ),
            position=Position(symbol=symbol, shares=remaining) if remaining else None,
        )
