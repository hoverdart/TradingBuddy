"""Approved policy assumptions for synthetic verification of the replay mandate."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from hashlib import sha256
from random import Random
from typing import Literal

from buddycore.accounting import CashAccount
from buddycore.contracts import Bar
from tradingbuddy.features import MINUTE, complete_minutes, five_minute_candle
from tradingbuddy.strategies.replay import EASTERN, Hypothesis, trend_history, trend_stop

CENT = Decimal("0.01")
SEED = 20261127
Arm = Literal["strategy", "random", "cash", "buy_and_hold"]


def entry_price_cap(close: Decimal) -> Decimal:
    return (close * Decimal("1.001")).quantize(CENT, rounding=ROUND_DOWN)


def sell_fee(price: Decimal, shares: int) -> Decimal:
    sec = (price * shares * Decimal("0.00002060")).quantize(CENT, rounding=ROUND_UP)
    taf = (shares * Decimal("0.000195")).quantize(CENT, rounding=ROUND_UP)
    return sec + min(taf, Decimal("9.79"))


def random_slot(session: date, hypothesis: Literal["H1", "H2"], bucket: int) -> int:
    key = f"{SEED}:{session.isoformat()}:{hypothesis}:{bucket}".encode()
    stride = 1 if hypothesis == "H1" else 5
    return bucket * 30 + stride * Random(int.from_bytes(sha256(key).digest())).randrange(
        30 // stride
    )


def control_stop(
    arm: Arm,
    hypothesis: Hypothesis,
    minutes: dict[datetime, Bar],
    *,
    cutoff: datetime,
    opening: datetime,
    closing: datetime,
) -> Decimal | None:
    if arm == "cash" or closing.astimezone(EASTERN).time() != time(16):
        return None
    local = cutoff.astimezone(EASTERN)
    if hypothesis == "H3":
        history = trend_history(minutes, opening=opening, cutoff=cutoff)
        key = f"{SEED}:{local.date().isoformat()}:H3".encode()
        selected = Random(int.from_bytes(sha256(key).digest())).randrange(2) == 1
        return trend_stop(history[-1]) if history and selected else None
    offset = (local.hour * 60 + local.minute) - 600
    if not 0 <= offset < 330:
        return None
    if arm == "random" and offset != random_slot(local.date(), hypothesis, offset // 30):
        return None
    current = minutes.get(cutoff - MINUTE)
    if current is None or not current.volume:
        return None
    if arm == "buy_and_hold":
        stop = current.low - CENT
    elif hypothesis == "H1":
        if cutoff < opening + 31 * MINUTE or not complete_minutes(minutes, opening, 30):
            return None
        if cutoff - 2 * MINUTE not in minutes:
            return None
        stop = current.low
    else:
        elapsed = (cutoff - opening) // MINUTE
        if elapsed < 35 or not complete_minutes(minutes, opening, elapsed):
            return None
        candle = five_minute_candle(minutes, cutoff - 5 * MINUTE)
        if candle is None:
            return None
        stop = candle.low - CENT
    return stop if stop > 0 else None


def cash_equity(account: CashAccount) -> Decimal:
    return account.settled_cash + sum(credit.amount for credit in account.pending)


@dataclass(frozen=True)
class RiskCarry:
    week_start: date
    week_equity: Decimal
    peak_equity: Decimal


@dataclass
class SessionRisk:
    opening_equity: Decimal
    carry: RiskCarry
    profit_stop: bool
    halt: str | None = None
    profit_reached: bool = False
    attempts: int = 0
    last_attempt: datetime | None = None

    @classmethod
    def start(
        cls, session: date, equity: Decimal, carry: RiskCarry | None, profit_stop: bool
    ) -> "SessionRisk":
        week = session - timedelta(days=session.weekday())
        week_equity = carry.week_equity if carry and carry.week_start == week else equity
        peak = max(carry.peak_equity, equity) if carry else equity
        return cls(equity, RiskCarry(week, week_equity, peak), profit_stop)

    def mark(self, equity: Decimal) -> None:
        peak = max(self.carry.peak_equity, equity)
        self.carry = RiskCarry(self.carry.week_start, self.carry.week_equity, peak)
        if equity <= peak * Decimal("0.97"):
            self.halt = "drawdown_halt"
        elif equity <= self.carry.week_equity * Decimal("0.985"):
            if self.halt in (None, "daily_halt"):
                self.halt = "weekly_halt"
        elif equity <= self.opening_equity * Decimal("0.995"):
            self.halt = self.halt or "daily_halt"
        if self.profit_stop and equity >= self.opening_equity * Decimal("1.01"):
            self.profit_reached = True

    def entry_allowed(self, cutoff: datetime) -> bool:
        return (
            self.halt is None
            and not self.profit_reached
            and self.attempts < 4
            and (self.last_attempt is None or cutoff - self.last_attempt >= 5 * MINUTE)
        )
