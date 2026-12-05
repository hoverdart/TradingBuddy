"""Synthetic-only rehearsal of shared quote eligibility and settled-cash accounting."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from buddycore.accounting import CashAccount, Position
from buddycore.contracts import Fill, MarketObservation, OrderIntent, utc
from buddycore.execution.sim import SubsequentQuoteSimulator
from buddycore.quotes import observed_raw_quote
from tradingbuddy.data.calendar import schedule

SYMBOLS = tuple("ABCDEFGHIJK")
MAX_AGE = timedelta(seconds=2)
EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Wallet:
    cash: CashAccount
    holdings: tuple[Position, ...] = ()

    def __post_init__(self) -> None:
        names = {position.symbol for position in self.holdings}
        if self.cash.position is not None or len(names) != len(self.holdings):
            raise ValueError("Expected one shared cash balance and distinct sector positions")
        if names - set(SYMBOLS):
            raise ValueError("Only synthetic symbols can enter the sector rehearsal")

    def advance(self, session: date) -> "Wallet":
        return Wallet(self.cash.advance(session), self.holdings)

    def post(self, intent: OrderIntent, fill: Fill, settlement: date) -> "Wallet":
        positions = {position.symbol: position for position in self.holdings}
        shares = int(fill.quantity)
        if intent.side == "buy":
            prior = positions.get(fill.symbol)
            cash = self.cash.buy(fill.symbol, shares, fill.price, fill.fees)
            shares += prior.shares if prior else 0
            positions[fill.symbol] = Position(symbol=fill.symbol, shares=shares)
        else:
            cash = self.cash.model_copy(update={"position": positions.get(fill.symbol)})
            cash = cash.sell(fill.symbol, shares, fill.price, fill.fees, settlement)
            if cash.position is None:
                positions.pop(fill.symbol)
            else:
                positions[fill.symbol] = cash.position
        return Wallet(
            cash.model_copy(update={"position": None}),
            tuple(positions[symbol] for symbol in sorted(positions)),
        )


@dataclass(frozen=True)
class ArmResult:
    wallet: Wallet
    status: str
    fills: tuple[Fill, ...] = ()


@dataclass(frozen=True)
class SessionResult:
    session_date: date
    cutoff_at: datetime
    status: str
    quote_failures: Mapping[str, str]
    arms: Mapping[str, ArmResult]


@dataclass(frozen=True)
class SectorSession:
    date: date
    open_at: datetime
    close_at: datetime
    settles_on: date
    scheduled: bool


def sector_session(cutoff: datetime) -> SectorSession:
    session = utc(cutoff).astimezone(EASTERN).date()
    calendar = schedule(
        session.replace(day=1).isoformat(), (session + timedelta(days=14)).isoformat()
    )
    day = session.isoformat()
    if day not in calendar.index:
        raise ValueError("The rehearsal cutoff must be on an exchange session")
    timing = calendar.loc[day]
    if not timing.open <= cutoff < timing.close:
        raise ValueError("The rehearsal cutoff must fall inside the regular session")
    return SectorSession(
        session,
        timing.open,
        timing.close,
        calendar[calendar.index.date > session].index[0].date(),
        session == calendar.index[0].date(),
    )


def synthetic_quote(row: MarketObservation, session: date) -> bool:
    return (
        row.feed == "synthetic"
        and row.symbol in SYMBOLS
        and row.session_date == session
        and row.quote is not None
        and row.quote.timestamp == row.event_time == row.exchange_timestamp
    )


def quote_failures(
    quotes: Sequence[MarketObservation], session: date, opened: datetime, cutoff: datetime
) -> dict[str, str]:
    visible = defaultdict(list)
    for row in quotes:
        if row.session_date != session or row.available_at > cutoff:
            continue
        if row.feed != "synthetic" or row.symbol not in SYMBOLS:
            raise ValueError("The rehearsal uses only synthetic observations")
        visible[row.symbol].append(row)
    failures = {}
    for symbol in SYMBOLS:
        if not visible[symbol]:
            failures[symbol] = "missing"
            continue
        latest_time = max(row.event_time for row in visible[symbol])
        latest = [row for row in visible[symbol] if row.event_time == latest_time]
        quote, *other_quotes = map(observed_raw_quote, latest)
        if quote is None or any(other is None for other in other_quotes):
            failures[symbol] = "unusable"
        elif any(other != quote for other in other_quotes):
            failures[symbol] = "ambiguous"
        elif latest_time < opened or cutoff - latest_time > MAX_AGE:
            failures[symbol] = "stale"
        elif not quote.bid_size or not quote.ask_size or quote.bid > quote.ask:
            failures[symbol] = "unusable"
    return failures


def _apply_fixture(
    wallet: Wallet,
    plan: Sequence[OrderIntent],
    quotes: Mapping[str, MarketObservation],
    cutoff: datetime,
    execution_cutoff: datetime,
    settlement: date,
) -> ArmResult:
    initial = wallet
    names = {intent.symbol for intent in plan}
    if len(names) != len(plan) or names - set(SYMBOLS):
        raise ValueError("Each arm needs at most one instruction per synthetic symbol")
    simulator = SubsequentQuoteSimulator()
    fills = []
    for intent in sorted(plan, key=lambda order: (order.side == "buy", order.symbol)):
        if (
            intent.event_time != cutoff
            or intent.available_at != cutoff
            or intent.session_date != wallet.cash.session_date
            or intent.mode != "replay"
        ):
            raise ValueError("Hypothetical intent must belong to the current replay decision")
        quote = quotes.get(intent.symbol)
        if quote is None:
            return ArmResult(initial, "missing_fill_quote")
        if not synthetic_quote(quote, wallet.cash.session_date):
            raise ValueError("The rehearsal requires a synthetic execution quote")
        fill = simulator.fill(intent, quote, as_of=execution_cutoff, fees=Decimal(0))
        if fill is None:
            return ArmResult(initial, "unavailable_fill")
        if intent.side == "buy" and fill.price * fill.quantity > wallet.cash.settled_cash:
            return ArmResult(initial, "insufficient_settled_cash")
        wallet = wallet.post(intent, fill, settlement)
        fills.append(fill)
    return ArmResult(wallet, "applied" if fills else "no_change", tuple(fills))


def rehearse_session(
    wallets: Mapping[str, Wallet],
    decision_quotes: Sequence[MarketObservation],
    cutoff: datetime,
    *,
    plans: Mapping[str, Sequence[OrderIntent]],
    execution_quotes: Mapping[str, MarketObservation],
    execution_cutoff: datetime,
) -> SessionResult:
    cutoff = utc(cutoff)
    clock = sector_session(cutoff)
    session = clock.date
    if clock.scheduled and any(
        wallet.cash.session_date >= clock.date for wallet in wallets.values()
    ):
        raise ValueError("A scheduled rehearsal requires the original pre-session wallets")
    advanced = {arm: wallet.advance(session) for arm, wallet in wallets.items()}
    if not clock.scheduled:
        arms = {arm: ArmResult(wallet, "unscheduled") for arm, wallet in advanced.items()}
        return SessionResult(session, cutoff, "unscheduled", {}, arms)
    failures = quote_failures(decision_quotes, session, clock.open_at, cutoff)
    if failures:
        arms = {arm: ArmResult(wallet, "quotes_blocked") for arm, wallet in advanced.items()}
        return SessionResult(session, cutoff, "quotes_blocked", failures, arms)
    execution_cutoff = utc(execution_cutoff)
    if not cutoff < execution_cutoff < clock.close_at or set(plans) != set(advanced):
        raise ValueError("Each eligible arm needs a plan and a later regular-session fill cutoff")
    arms = {
        arm: _apply_fixture(
            wallet, plans[arm], execution_quotes, cutoff, execution_cutoff, clock.settles_on
        )
        for arm, wallet in advanced.items()
    }
    return SessionResult(session, cutoff, "quotes_eligible", {}, arms)
