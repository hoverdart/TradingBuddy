"""Cash-account balances that require evidence to release pending proceeds."""

from datetime import date
from decimal import Decimal
from typing import Literal, Self

from buddycore.accounting import CashAccount


class ConfirmationRequiredCashAccount(CashAccount):
    settlement_requires_confirmation: Literal[True]

    @classmethod
    def from_account(cls, account: CashAccount) -> Self:
        return cls.model_validate(
            {**account.model_dump(), "settlement_requires_confirmation": True}
        )

    def advance(self, session_date: date) -> Self:
        if session_date < self.session_date:
            raise ValueError("cannot move settlement backward")
        return self.model_copy(update={"session_date": session_date})

    def buy(self, symbol: str, shares: int, price: Decimal, fees: Decimal) -> Self:
        return self.from_account(super().buy(symbol, shares, price, fees))

    def sell(
        self, symbol: str, shares: int, price: Decimal, fees: Decimal, settles_on: date
    ) -> Self:
        return self.from_account(super().sell(symbol, shares, price, fees, settles_on))
