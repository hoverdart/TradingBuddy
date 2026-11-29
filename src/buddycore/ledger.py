"""Append-only in-memory replay ledger with idempotent fill application."""

from dataclasses import dataclass
from threading import Lock

import exchange_calendars as xcals

from buddycore.accounting import CashAccount
from buddycore.contracts import Fill, OrderIntent


@dataclass(frozen=True)
class Posting:
    intent: OrderIntent
    fill: Fill
    account: CashAccount


class FillLedger:
    def __init__(self, opening: CashAccount, *, calendar_name: str = "XNYS") -> None:
        self._opening = opening
        self._calendar = xcals.get_calendar(calendar_name)
        self._postings: dict[str, Posting] = {}
        self._filled_orders: set[str] = set()
        self._lock = Lock()

    @property
    def postings(self) -> tuple[Posting, ...]:
        with self._lock:
            return tuple(self._postings.values())

    def apply(self, intent: OrderIntent, fill: Fill) -> Posting:
        with self._lock:
            previous = self._postings.get(fill.fill_id)
            if previous is not None:
                if previous.intent != intent or previous.fill != fill:
                    raise ValueError("conflicting fill identifier")
                return previous
            if (
                intent.mode != "replay"
                or intent.client_order_id in self._filled_orders
                or fill.broker_order_id != intent.client_order_id
                or fill.symbol != intent.symbol
                or fill.session_date is None
                or fill.session_date != intent.session_date
                or not self._calendar.is_session(fill.session_date.isoformat())
                or fill.event_time <= intent.available_at
                or fill.event_time >= intent.submission_deadline
                or fill.quantity != intent.quantity
                or fill.quantity != fill.quantity.to_integral_value()
                or fill.remaining_quantity != 0
            ):
                raise ValueError("fill does not match an unfilled whole-share replay intent")
            if intent.price_constraint is not None and (
                (intent.side == "buy" and fill.price > intent.price_constraint)
                or (intent.side == "sell" and fill.price < intent.price_constraint)
            ):
                raise ValueError("fill breaches the intent price constraint")
            latest = next(reversed(self._postings.values()), None)
            if latest is not None and fill.available_at < latest.fill.available_at:
                raise ValueError("fill arrived before the ledger cutoff")
            account = (latest.account if latest else self._opening).advance(fill.session_date)
            shares = int(fill.quantity)
            if intent.side == "buy":
                account = account.buy(fill.symbol, shares, fill.price, fill.fees)
            else:
                settles_on = self._calendar.next_session(fill.session_date.isoformat()).date()
                account = account.sell(fill.symbol, shares, fill.price, fill.fees, settles_on)
            posting = Posting(intent=intent, fill=fill, account=account)
            self._postings[fill.fill_id] = posting
            self._filled_orders.add(intent.client_order_id)
            return posting
