"""Offline fill policy contract."""

from datetime import datetime
from decimal import Decimal
from typing import Protocol

from buddycore.contracts import Fill, MarketObservation, OrderIntent


class FillSimulator(Protocol):
    def fill(
        self,
        intent: OrderIntent,
        observation: MarketObservation,
        *,
        as_of: datetime,
        fees: Decimal,
    ) -> Fill | None: ...
