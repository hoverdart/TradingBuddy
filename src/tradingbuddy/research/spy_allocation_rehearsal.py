"""Compare supplied synthetic SPY allocations with common cash and quote constraints."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import chain
from typing import Annotated

from pydantic import Field

from buddycore.accounting import CashAccount, Position
from buddycore.confirmed_cash import ConfirmationRequiredCashAccount
from buddycore.contracts import Fill, MarketObservation, OrderIntent, Record, utc
from buddycore.execution.sim import SubsequentQuoteSimulator
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.distribution_rehearsal import (
    EASTERN,
    ClosingHolding,
    DistributionBooking,
    DistributionNotice,
    DistributionPayment,
    DistributionState,
    MatchedCredit,
    rehearse_distribution,
)
from tradingbuddy.research.limit_rehearsal import OrderState, OrderUpdate, replay_limit_evidence
from tradingbuddy.research.settlement_calendar import (
    PublishedSettlementDate,
    published_settlement_date,
)

SYMBOL = "SYNTHETIC_SPY"
ZERO = Decimal(0)


class AllocationTarget(Record):
    weight: Annotated[Decimal, Field(ge=0, le=1)]


@dataclass(frozen=True)
class DistributionEvidence:
    closing_holding: ClosingHolding | None
    notices: tuple[DistributionNotice, ...]
    payment: DistributionPayment | None = None
    booking: DistributionBooking | None = None


@dataclass(frozen=True)
class AllocationAccount:
    cash: ConfirmationRequiredCashAccount | CashAccount
    credits: tuple[MatchedCredit, ...] = ()

    @property
    def shares(self) -> int:
        return self.cash.position.shares if self.cash.position else 0

    @property
    def holdings(self) -> tuple[Position, ...]:
        return (self.cash.position,) if self.cash.position else ()

    def apply_credit(self, credit: MatchedCredit | None) -> "AllocationAccount":
        if credit is None:
            return self
        prior = next((item for item in self.credits if item.receipt_id == credit.receipt_id), None)
        if prior is not None:
            if prior != credit:
                raise ValueError("Conflicting synthetic distribution credit receipt")
            return self
        if credit.booking_id is not None:
            booked = next(
                (item for item in self.credits if item.booking_id == credit.booking_id), None
            )
            if booked is not None:
                if booked.amount != credit.amount:
                    raise ValueError("Conflicting synthetic distribution booking amount")
                return self
        cash = self.cash.model_copy(update={"settled_cash": self.cash.settled_cash + credit.amount})
        return AllocationAccount(cash, (*self.credits, credit))

    def post(self, intent: OrderIntent, fill: Fill, settlement: date) -> "AllocationAccount":
        return post_fixture_fill(self, fill, intent.side, settlement)


@dataclass(frozen=True)
class AllocationArm:
    account: AllocationAccount
    target: AllocationTarget
    distribution: DistributionEvidence | None = None


@dataclass(frozen=True)
class AllocationResult:
    account: AllocationAccount
    status: str
    target_shares: int | None = None
    planned_delta: int = 0
    fill: Fill | None = None
    order: OrderState | None = None
    observed_fills: tuple[Fill, ...] = ()
    settlement_notice: PublishedSettlementDate | None = None

    @property
    def reserved_cash(self) -> Decimal:
        return self.order.reserved_cash if self.order is not None else ZERO


def visible_quote(row, *, session, opened, cutoff, max_age):
    if row is None or row.available_at > cutoff:
        return None
    if row.feed != "synthetic" or row.symbol != SYMBOL:
        raise ValueError("Allocation rehearsal accepts synthetic SPY observations only")
    quote = row.quote
    if (
        quote is None
        or row.session_date != session
        or row.availability_basis != "observed_receipt"
        or row.adjustment != "raw"
        or quote.timestamp != row.event_time
        or quote.bid > quote.ask
        or not opened <= quote.timestamp <= cutoff
        or cutoff - quote.timestamp > max_age
        or not quote.bid_size
        or not quote.ask_size
    ):
        return None
    return quote


def projected_distribution(evidence, cutoff):
    if evidence is None:
        return DistributionState("absent")
    return rehearse_distribution(
        cutoff,
        closing_holding=evidence.closing_holding,
        notices=evidence.notices,
        payment=evidence.payment,
        booking=evidence.booking,
    )


def size_arm(account, target, receivable, quote):
    cash = account.cash
    held = account.shares
    midpoint = (quote.bid + quote.ask) / 2
    pending = sum((credit.amount for credit in cash.pending), ZERO)
    sizing_base = cash.settled_cash + pending + receivable + held * midpoint
    desired = int(target.weight * sizing_base // midpoint)
    difference = desired - held
    if difference > 0:
        delta = min(difference, int(cash.settled_cash // quote.ask), int(quote.ask_size))
    else:
        delta = -min(-difference, int(quote.bid_size))
    return desired, delta


def post_fixture_fill(account, fill, side, settles_on):
    cash = account.cash
    shares = int(fill.quantity)
    if side == "buy":
        flat = cash.model_copy(update={"position": None})
        spent = flat.buy(SYMBOL, shares, fill.price, fill.fees)
        updated = spent.model_copy(
            update={"position": Position(symbol=SYMBOL, shares=account.shares + shares)}
        )
    else:
        updated = cash.sell(SYMBOL, shares, fill.price, fill.fees, settles_on)
    return replace(account, cash=updated)


def require_no_visible_events(evidence: Iterable[OrderUpdate | Fill], as_of: datetime) -> None:
    if any(event.available_at <= as_of for event in evidence):
        raise ValueError("Visible execution evidence requires an eligible SPY instruction")


def rehearse_spy_allocations(
    arms: Mapping[str, AllocationArm],
    *,
    decision_at: datetime,
    decision_quote: MarketObservation | None,
    fill_quote: MarketObservation | None,
    as_of: datetime,
    expires_at: datetime,
    max_quote_age: timedelta,
    limit_evidence: Mapping[str, Sequence[OrderUpdate | Fill]] | None = None,
    require_published_settlement: bool = False,
) -> dict[str, AllocationResult]:
    """Replay pre-session accounts with an optional shared published-settlement gate for sales."""
    decision_at, as_of, expires_at = map(utc, (decision_at, as_of, expires_at))
    day = decision_at.astimezone(EASTERN).date()
    calendar = schedule(day.replace(day=1).isoformat(), (day + timedelta(days=14)).isoformat())
    current, following = calendar.iloc[:2].itertuples()
    if (
        not arms
        or day != current.Index.date()
        or decision_at != current.open + timedelta(minutes=2)
        or not decision_at < expires_at <= current.close
        or as_of < decision_at
        or max_quote_age < timedelta(0)
    ):
        raise ValueError(
            "Require a scheduled synthetic opening decision and valid execution bounds"
        )
    if limit_evidence is not None and (
        fill_quote is not None or limit_evidence.keys() != arms.keys()
    ):
        raise ValueError("Use one synthetic execution path and supply a receipt stream per arm")
    evidence = limit_evidence or {}
    for arm in arms.values():
        position = arm.account.cash.position
        if arm.account.cash.session_date >= day or (
            position is not None and position.symbol != SYMBOL
        ):
            raise ValueError("Use original pre-session cash snapshots for synthetic SPY")

    states = {
        name: projected_distribution(arm.distribution, decision_at) for name, arm in arms.items()
    }
    accounts = {
        name: replace(arm.account, cash=arm.account.cash.advance(day)).apply_credit(
            states[name].credit
        )
        for name, arm in arms.items()
    }
    quote = visible_quote(
        decision_quote, session=day, opened=current.open, cutoff=decision_at, max_age=max_quote_age
    )
    missing_inputs = quote is None or any(
        arm.target.available_at > decision_at or arm.target.session_date != day
        for arm in arms.values()
    )
    unresolved_distribution = any(
        state.status
        in {
            "awaiting_notice",
            "awaiting_prior_close_holding",
            "payment_unreconciled",
            "credited_terms_changed",
        }
        for state in states.values()
    )
    if missing_inputs or unresolved_distribution:
        require_no_visible_events(chain.from_iterable(evidence.values()), as_of)
        status = "decision_inputs_unavailable" if missing_inputs else "distribution_unresolved"
        return {name: AllocationResult(account, status) for name, account in accounts.items()}

    sizing = {
        name: size_arm(accounts[name], arm.target, states[name].receivable, quote)
        for name, arm in arms.items()
    }
    notice = None
    if require_published_settlement and any(delta < 0 for _, delta in sizing.values()):
        notice = published_settlement_date(day, as_of=decision_at)
        if notice is None:
            require_no_visible_events(chain.from_iterable(evidence.values()), as_of)
            return {
                name: AllocationResult(account, "settlement_unresolved", sizing[name][0])
                for name, account in accounts.items()
            }
    settles_on = notice.settles_on if notice is not None else following.Index.date()

    fill_cutoff = (
        fill_quote.available_at
        if fill_quote is not None and decision_at < fill_quote.available_at <= as_of
        else None
    )
    if fill_cutoff is not None and (
        fill_cutoff >= expires_at
        or visible_quote(
            fill_quote, session=day, opened=current.open, cutoff=fill_cutoff, max_age=max_quote_age
        )
        is None
    ):
        fill_cutoff = None
    results = {}
    simulator = SubsequentQuoteSimulator()
    for name, (desired, delta) in sizing.items():
        account = accounts[name]
        if delta == 0:
            require_no_visible_events(evidence.get(name, ()), as_of)
            status = "target_met" if account.shares == desired else "no_fundable_change"
            results[name] = AllocationResult(account, status, desired)
            continue
        side = "buy" if delta > 0 else "sell"
        settlement_notice = notice if side == "sell" else None
        identity = f"synthetic-spy:{day}:{name}"
        intent = OrderIntent(
            event_time=decision_at,
            available_at=decision_at,
            session_date=day,
            client_order_id=identity,
            decision_id=identity,
            risk_id=identity,
            mode="replay",
            symbol=SYMBOL,
            side=side,
            notional=None,
            quantity=abs(delta),
            order_type="limit" if limit_evidence is not None else "market",
            price_constraint=quote.ask if side == "buy" else quote.bid,
            status="proposed",
            submission_deadline=expires_at,
        )
        if limit_evidence is not None:
            account, (order,), fills = replay_limit_evidence(
                account,
                symbols=(SYMBOL,),
                intents=(intent,),
                evidence=evidence[name],
                decision_at=decision_at,
                as_of=as_of,
                close_at=current.close,
                settles_on=settles_on,
            )
            results[name] = AllocationResult(
                account,
                order.status,
                desired,
                delta,
                order=order,
                observed_fills=fills,
                settlement_notice=settlement_notice,
            )
            continue
        fill = (
            simulator.fill(intent, fill_quote, as_of=fill_cutoff, fees=ZERO)
            if fill_cutoff
            else None
        )
        if fill is not None:
            account = account.post(intent, fill, settles_on)
            status = "filled"
        else:
            status = "execution_expired" if as_of >= expires_at else "execution_unavailable"
        results[name] = AllocationResult(
            account, status, desired, delta, fill, settlement_notice=settlement_notice
        )
    return results
