"""Replay explicit partial fills and cancellations in the synthetic sector rehearsal."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from buddycore.contracts import Fill, MarketObservation, OrderIntent, utc
from tradingbuddy.research.limit_rehearsal import OrderState, replay_limit_evidence
from tradingbuddy.research.limit_rehearsal import OrderUpdate as OrderUpdate
from tradingbuddy.research.sector_rebalance import SYMBOLS, Wallet, quote_failures, sector_session


@dataclass(frozen=True)
class PartialRebalance:
    wallet: Wallet
    status: str
    quote_failures: Mapping[str, str]
    orders: tuple[OrderState, ...] = ()
    fills: tuple[Fill, ...] = ()

    @property
    def reserved_cash(self) -> Decimal:
        return sum((order.reserved_cash for order in self.orders), Decimal(0))


def replay_partial_rebalance(
    opening: Wallet,
    decision_quotes: Sequence[MarketObservation],
    decision_at: datetime,
    *,
    intents: Sequence[OrderIntent],
    evidence: Sequence[OrderUpdate | Fill],
    as_of: datetime,
) -> PartialRebalance:
    decision_at, as_of = utc(decision_at), utc(as_of)
    clock = sector_session(decision_at)
    if not clock.scheduled or opening.cash.session_date >= clock.date or as_of < decision_at:
        raise ValueError("Replay requires a scheduled decision and its original pre-session wallet")
    wallet = opening.advance(clock.date)
    failures = quote_failures(decision_quotes, clock.date, clock.open_at, decision_at)
    if failures:
        if any(event.available_at <= as_of for event in evidence):
            raise ValueError("Visible execution evidence conflicts with the blocked decision")
        return PartialRebalance(wallet, "quotes_blocked", failures)

    wallet, orders, fills = replay_limit_evidence(
        wallet,
        symbols=SYMBOLS,
        intents=intents,
        evidence=evidence,
        decision_at=decision_at,
        as_of=as_of,
        close_at=clock.close_at,
        settles_on=clock.settles_on,
    )
    return PartialRebalance(wallet, "quotes_eligible", {}, orders, fills)
