from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.accounting import CashAccount
from buddycore.confirmed_cash import ConfirmationRequiredCashAccount
from buddycore.contracts import MarketObservation, OrderIntent, Quote
from buddycore.execution.sim import SubsequentQuoteSimulator
from buddycore.ledger import FillLedger
from buddycore.risk import EntryLimits, EntryRequest, size_entry

SESSION = date(2024, 5, 24)
START = datetime(2024, 5, 24, 14, tzinfo=UTC)


def intent(side: str, when: datetime, *, quantity: int = 3) -> OrderIntent:
    return OrderIntent(
        event_time=when,
        available_at=when,
        session_date=SESSION,
        client_order_id=side,
        decision_id=side,
        risk_id=side,
        mode="replay",
        symbol="TEST",
        side=side,
        notional=None,
        quantity=quantity,
        order_type="market",
        price_constraint=None,
        status="proposed",
        submission_deadline=when + timedelta(minutes=1),
    )


def observation(when: datetime, *, size: int = 3) -> MarketObservation:
    receipt = when + timedelta(seconds=1)
    return MarketObservation(
        event_time=when,
        available_at=receipt,
        session_date=SESSION,
        instrument_id="TEST",
        symbol="TEST",
        feed="synthetic",
        exchange_timestamp=when,
        received_time=receipt,
        retrieval_time=receipt,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic",
        adjustment="raw",
        quote=Quote(timestamp=when, bid="99.99", ask="100", bid_size=size, ask_size=size),
    )


def test_size_entry_applies_loss_notional_and_settled_cash_caps():
    account = CashAccount(session_date=SESSION, settled_cash="1000")
    limits = EntryLimits(
        session_open_equity="1000", notional_fraction="0.30", planned_loss_fraction="0.002"
    )
    request = EntryRequest(
        shares=8,
        entry_price="100",
        stop_price="99.50",
        estimated_entry_fees="0.10",
        estimated_round_trip_fees="0.20",
    )
    assert size_entry(account, request, limits).shares == 3
    assert (
        size_entry(account, request.model_copy(update={"stop_price": Decimal(99)}), limits).shares
        == 1
    )
    assert (
        size_entry(
            account.model_copy(update={"settled_cash": Decimal(100)}), request, limits
        ).shares
        == 0
    )
    assert (
        size_entry(account, request.model_copy(update={"stop_price": Decimal(100)}), limits).reason
        == "invalid_stop"
    )


def test_synthetic_fill_cannot_use_future_or_same_time_quote():
    simulator = SubsequentQuoteSimulator()
    order = intent("buy", START)
    quote = observation(START + timedelta(seconds=2))
    assert simulator.fill(order, quote, as_of=quote.event_time, fees=Decimal(0)) is None
    assert (
        simulator.fill(order, observation(START), as_of=quote.available_at, fees=Decimal(0)) is None
    )
    small = observation(quote.event_time, size=2)
    assert simulator.fill(order, small, as_of=small.available_at, fees=Decimal(0)) is None
    assert simulator.fill(order, quote, as_of=order.submission_deadline, fees=Decimal(0)) is None
    with pytest.raises(ValueError, match="offline"):
        simulator.fill(
            order.model_copy(update={"mode": "paper"}),
            quote,
            as_of=quote.available_at,
            fees=Decimal(0),
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"received_time": START},
        {"exchange_timestamp": START},
        {"adjustment": "split"},
    ],
    ids=["receipt-before-event", "exchange-clock-mismatch", "adjusted-quote"],
)
def test_synthetic_fill_rejects_incoherent_quote_evidence(changes):
    simulator = SubsequentQuoteSimulator()
    order = intent("buy", START)
    quote = observation(START + timedelta(seconds=2))
    invalid = MarketObservation.model_validate(quote.model_dump() | changes)

    assert simulator.fill(order, invalid, as_of=quote.available_at, fees=Decimal(0)) is None


def test_synthetic_fill_waits_for_availability_after_valid_receipt():
    simulator = SubsequentQuoteSimulator()
    order = intent("buy", START)
    quote = observation(START + timedelta(seconds=2))
    received = MarketObservation.model_validate(
        quote.model_dump() | {"received_time": quote.event_time}
    )

    before_available = received.available_at - timedelta(microseconds=1)
    assert simulator.fill(order, received, as_of=before_available, fees=Decimal(0)) is None
    fill = simulator.fill(order, received, as_of=quote.available_at, fees=Decimal(0))
    assert fill is not None
    assert fill.available_at == quote.available_at


def test_synthetic_fill_ledger_is_idempotent_and_settles_next_exchange_session():
    simulator = SubsequentQuoteSimulator()
    ledger = FillLedger(CashAccount(session_date=SESSION, settled_cash="400"))
    buy = intent("buy", START)
    buy_quote = observation(START + timedelta(seconds=2))
    entry = simulator.fill(buy, buy_quote, as_of=buy_quote.available_at, fees=Decimal("0.10"))
    assert entry is not None and entry.price == Decimal(100)
    with pytest.raises(ValueError, match="does not match"):
        ledger.apply(buy, entry.model_copy(update={"symbol": "OTHER"}))
    assert not ledger.postings
    opened = ledger.apply(buy, entry)
    assert opened.account.settled_cash == Decimal("99.90")
    assert ledger.apply(buy, entry) is opened
    with pytest.raises(ValueError, match="conflicting"):
        ledger.apply(buy, entry.model_copy(update={"fees": Decimal("0.20")}))
    with pytest.raises(ValueError, match="unfilled"):
        ledger.apply(buy, entry.model_copy(update={"fill_id": "other"}))

    sell = intent("sell", START + timedelta(seconds=4))
    sell_quote = observation(sell.event_time + timedelta(seconds=2))
    exit_fill = simulator.fill(
        sell, sell_quote, as_of=sell_quote.available_at, fees=Decimal("0.10")
    )
    assert exit_fill is not None and exit_fill.price == Decimal("99.99")
    closed = ledger.apply(sell, exit_fill).account
    assert closed.position is None
    assert closed.settled_cash == Decimal("99.90")
    assert closed.pending[0].settles_on == date(2024, 5, 28)
    assert closed.advance(date(2024, 5, 27)).settled_cash == closed.settled_cash
    settled = closed.advance(date(2024, 5, 28))
    assert not settled.pending
    assert settled.settled_cash == closed.settled_cash + closed.pending[0].amount


def test_confirmed_cash_policy_survives_fill_ledger_postings_and_serialization():
    opening = ConfirmationRequiredCashAccount(
        session_date=SESSION, settled_cash="300", settlement_requires_confirmation=True
    )
    ledger = FillLedger(opening)
    simulator = SubsequentQuoteSimulator()
    buy = intent("buy", START)
    buy_quote = observation(START + timedelta(seconds=2))
    entry = simulator.fill(buy, buy_quote, as_of=buy_quote.available_at, fees=Decimal(0))
    assert entry is not None
    assert ledger.apply(buy, entry).account.settlement_requires_confirmation

    sell = intent("sell", START + timedelta(seconds=4))
    sell_quote = observation(sell.event_time + timedelta(seconds=2))
    exit_fill = simulator.fill(sell, sell_quote, as_of=sell_quote.available_at, fees=Decimal(0))
    assert exit_fill is not None
    closed = ledger.apply(sell, exit_fill).account
    restored = ConfirmationRequiredCashAccount.model_validate_json(closed.model_dump_json())
    due = restored.pending[0].settles_on
    for day in (due, due + timedelta(days=1)):
        advanced = restored.advance(day)
        assert advanced.settled_cash == 0
        assert advanced.pending == restored.pending
        with pytest.raises(ValueError, match="settled cash"):
            advanced.buy("TEST", 1, Decimal(100), Decimal(0))

    legacy = CashAccount(session_date=SESSION, settled_cash=300)
    assert "settlement_requires_confirmation" not in legacy.model_dump(mode="json")
    assert CashAccount.model_validate_json(legacy.model_dump_json()) == legacy
