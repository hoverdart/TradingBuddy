from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.accounting import CashAccount, CashCredit, Position
from buddycore.contracts import Fill, MarketObservation, OrderIntent, Quote
from tradingbuddy.research.sector_partial_fills import OrderUpdate, replay_partial_rebalance
from tradingbuddy.research.sector_rebalance import SYMBOLS, Wallet, rehearse_session

JUNE = datetime(2026, 6, 1, 13, 32, tzinfo=UTC)
JULY = datetime(2026, 7, 1, 13, 32, tzinfo=UTC)


def observation(symbol, cutoff, *, event_offset=-1.0, receipt_offset=0.0, bid=30, size=10):
    event = cutoff + timedelta(seconds=event_offset)
    received = cutoff + timedelta(seconds=receipt_offset)
    return MarketObservation(
        event_time=event,
        available_at=received,
        session_date=cutoff.date(),
        instrument_id=symbol,
        symbol=symbol,
        feed="synthetic",
        exchange_timestamp=event,
        received_time=received,
        retrieval_time=received,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic",
        adjustment="raw",
        quote=Quote(timestamp=event, bid=bid, ask=bid + 1, bid_size=size, ask_size=size),
    )


def intent(arm, symbol, side, shares, cutoff):
    identifier = f"{arm}-{cutoff.date().isoformat()}-{symbol}"
    return OrderIntent(
        event_time=cutoff,
        available_at=cutoff,
        session_date=cutoff.date(),
        client_order_id=identifier,
        decision_id=identifier,
        risk_id=identifier,
        mode="replay",
        symbol=symbol,
        side=side,
        notional=None,
        quantity=shares,
        order_type="market",
        price_constraint=None,
        status="proposed",
        submission_deadline=cutoff + timedelta(seconds=2),
    )


def wallet(amount, positions, *, on=date(2026, 5, 29), due=()):
    return Wallet(
        CashAccount(
            session_date=on,
            settled_cash=amount,
            pending=tuple(CashCredit(amount=amount, settles_on=session) for session, amount in due),
        ),
        tuple(Position(symbol=symbol, shares=shares) for symbol, shares in positions),
    )


def carry(result):
    return {arm: row.wallet for arm, row in result.arms.items()}


def exercise(wallets, cutoff, quote_rows=(), *, plans=None, fill_quotes=None):
    return rehearse_session(
        wallets,
        quote_rows,
        cutoff,
        plans={} if plans is None else plans,
        execution_quotes={} if fill_quotes is None else fill_quotes,
        execution_cutoff=cutoff + timedelta(seconds=1),
    )


def test_shared_skip_carries_positions_and_credits_until_next_scheduled_session():
    next_day = JUNE.date() + timedelta(days=1)
    starting = {
        "ranked": wallet(25, [("A", 2), ("C", 1)], due=[(JUNE.date(), 5), (next_day, 10)]),
        "equal": wallet(
            60, [("A", 1), ("B", 1), ("D", 2)], due=[(JUNE.date(), 20), (next_day, 10)]
        ),
        "frozen": wallet(31, [("H", 4)]),
    }
    quotes = [observation(symbol, JUNE) for symbol in SYMBOLS if symbol != "K"]
    stale = observation("K", JUNE, event_offset=-3)
    late = observation("K", JUNE, event_offset=-0.25, receipt_offset=0.000001)
    blocked = exercise(starting, JUNE, [*quotes, stale])
    assert exercise(starting, JUNE, [*quotes, stale, late]) == blocked
    assert blocked.status == "quotes_blocked"
    assert blocked.quote_failures == {"K": "stale"}
    assert all(not arm.fills for arm in blocked.arms.values())
    assert carry(blocked) == {arm: starting[arm].advance(JUNE.date()) for arm in starting}
    assert blocked.arms["ranked"].wallet.cash.settled_cash == 30
    assert blocked.arms["ranked"].wallet.cash.pending == (
        CashCredit(amount=10, settles_on=next_day),
    )

    next_cutoff = JUNE + timedelta(days=1)
    next_quotes = [observation(symbol, next_cutoff) for symbol in SYMBOLS]
    between = exercise(carry(blocked), next_cutoff, next_quotes)
    assert between.status == "unscheduled"
    assert between.arms["ranked"].wallet.cash.settled_cash == 40
    assert between.arms["equal"].wallet.cash.settled_cash == 90
    assert all(arm.wallet.holdings == starting[name].holdings for name, arm in between.arms.items())
    assert all(not arm.fills and not arm.wallet.cash.pending for arm in between.arms.values())

    july_quotes = [observation(symbol, JULY) for symbol in SYMBOLS]
    plans = {
        "ranked": [intent("ranked", "A", "sell", 2, JULY), intent("ranked", "B", "buy", 2, JULY)],
        "equal": [intent("equal", "B", "buy", 2, JULY), intent("equal", "A", "sell", 1, JULY)],
        "frozen": [intent("frozen", "B", "buy", 1, JULY)],
    }
    fill_quotes = {
        "A": observation("A", JULY, event_offset=0.75, receipt_offset=0.80, bid=24),
        "B": observation("B", JULY, event_offset=0.75, receipt_offset=0.80),
    }
    ready = exercise(carry(between), JULY, july_quotes, plans=plans, fill_quotes=fill_quotes)
    assert ready.status == "quotes_eligible"
    no_cash = ready.arms["ranked"]
    assert no_cash.status == "insufficient_settled_cash" and not no_cash.fills
    assert no_cash.wallet == between.arms["ranked"].wallet.advance(JULY.date())
    equal = ready.arms["equal"]
    assert equal.status == "applied" and [fill.symbol for fill in equal.fills] == ["A", "B"]
    assert all(fill.event_time > ready.cutoff_at for fill in equal.fills)
    assert equal.wallet.cash.settled_cash == 28
    assert equal.wallet.cash.pending == (CashCredit(amount=24, settles_on=date(2026, 7, 2)),)
    assert equal.wallet.holdings == (Position(symbol="B", shares=3), Position(symbol="D", shares=2))
    assert ready.arms["frozen"].wallet.cash.settled_cash == 0
    assert (
        exercise(carry(between), JULY, july_quotes, plans=plans, fill_quotes=fill_quotes) == ready
    )
    with pytest.raises(ValueError, match="original pre-session wallets"):
        exercise(carry(ready), JULY, july_quotes, plans=plans, fill_quotes=fill_quotes)

    settled = exercise(carry(ready), JULY + timedelta(days=1))
    assert settled.arms["equal"].wallet.cash.settled_cash == 52
    assert not settled.arms["equal"].wallet.cash.pending


def test_conflicting_and_unusable_latest_quotes_block_every_arm():
    starting = {"equal": wallet(100, [("B", 1)])}
    quotes = [observation(symbol, JUNE) for symbol in SYMBOLS]
    duplicate = observation("A", JUNE, bid=31)
    zero_depth = observation("B", JUNE, event_offset=-0.5, size=0)
    result = exercise(starting, JUNE, [*quotes, duplicate, zero_depth])
    assert result.status == "quotes_blocked"
    assert result.quote_failures == {"A": "ambiguous", "B": "unusable"}
    assert result.arms["equal"].wallet.holdings == starting["equal"].holdings


@pytest.mark.parametrize(
    "changes",
    [{"received_time": JUNE - timedelta(seconds=1)}, {"adjustment": "split"}],
    ids=["receipt-before-event", "adjusted-quote"],
)
def test_invalid_latest_decision_quote_blocks_sector_plan_without_fallback(changes):
    starting = {"equal": wallet(100, [])}
    quotes = [observation(symbol, JUNE) for symbol in SYMBOLS]
    latest = observation("B", JUNE, event_offset=-0.5)
    invalid = MarketObservation.model_validate(latest.model_dump() | changes)
    plans = {"equal": [intent("equal", "B", "buy", 1, JUNE)]}
    fill_quotes = {"B": observation("B", JUNE, event_offset=0.5, receipt_offset=0.6)}

    result = exercise(starting, JUNE, [*quotes, invalid], plans=plans, fill_quotes=fill_quotes)

    assert result.status == "quotes_blocked"
    assert result.quote_failures == {"B": "unusable"}
    assert result.arms["equal"].wallet == starting["equal"].advance(JUNE.date())
    assert not result.arms["equal"].fills


def test_simulator_rejects_same_time_fill_and_settles_weekend_sale():
    cutoff = datetime(2025, 8, 1, 13, 32, tzinfo=UTC)
    starting = {"ranked": wallet(0, [("A", 1)], on=date(2025, 7, 31))}
    quotes = [observation(symbol, cutoff) for symbol in SYMBOLS]
    plans = {"ranked": [intent("ranked", "A", "sell", 1, cutoff)]}
    same = {"A": observation("A", cutoff, event_offset=0)}
    blocked = exercise(starting, cutoff, quotes, plans=plans, fill_quotes=same)
    assert blocked.arms["ranked"].status == "unavailable_fill"
    assert carry(blocked)["ranked"].holdings == starting["ranked"].holdings
    next_quote = {"A": observation("A", cutoff, event_offset=0.75, receipt_offset=0.80)}
    ready = exercise(starting, cutoff, quotes, plans=plans, fill_quotes=next_quote)
    assert ready.arms["ranked"].wallet.cash.pending == (
        CashCredit(amount=30, settles_on=date(2025, 8, 4)),
    )
    monday = exercise(carry(ready), cutoff + timedelta(days=3))
    assert monday.arms["ranked"].wallet.cash.settled_cash == 30
    assert not monday.arms["ranked"].wallet.cash.pending


PARTIAL_DAY = datetime(2025, 8, 1, 13, 32, tzinfo=UTC)


def limit_plan(symbol, side, shares, limit):
    return intent("partial", symbol, side, shares, PARTIAL_DAY).model_copy(
        update={"order_type": "limit", "price_constraint": Decimal(limit)}
    )


def order_event(order, action, millis):
    when = PARTIAL_DAY + timedelta(milliseconds=millis)
    return OrderUpdate(
        event_id=f"{order.client_order_id}-{action}",
        client_order_id=order.client_order_id,
        action=action,
        event_time=when,
        available_at=when,
        session_date=PARTIAL_DAY.date(),
    )


def partial_fill(order, label, millis, *, price, shares, remaining, receipt_ms=0):
    when = PARTIAL_DAY + timedelta(milliseconds=millis)
    return Fill(
        fill_id=label,
        broker_order_id=order.client_order_id,
        symbol=order.symbol,
        quantity=shares,
        price=price,
        fees=0,
        quote_at_decision=None,
        quote_at_submission=None,
        quote_at_fill=None,
        slippage=None,
        remaining_quantity=remaining,
        event_time=when,
        available_at=when + timedelta(milliseconds=receipt_ms),
        session_date=PARTIAL_DAY.date(),
    )


def test_partial_sale_is_kept_when_replacement_cannot_use_pending_proceeds():
    opening = wallet(40, [("A", 5)], on=date(2025, 7, 31))
    quotes = [observation(symbol, PARTIAL_DAY) for symbol in SYMBOLS]
    sale = limit_plan("A", "sell", 3, 25)
    purchase = limit_plan("B", "buy", 2, 30)
    observed_fill = partial_fill(sale, "sale-1", 200, price=25, shares=1, remaining=2)
    events = [
        order_event(sale, "activate", 100),
        observed_fill,
        order_event(sale, "cancel", 300),
        order_event(purchase, "activate", 400),
        observed_fill,
    ]
    replayed = replay_partial_rebalance(
        opening,
        quotes,
        PARTIAL_DAY,
        intents=[sale, purchase],
        evidence=events,
        as_of=PARTIAL_DAY + timedelta(seconds=1),
    )
    assert replayed.fills == (observed_fill,)
    assert [(order.status, order.remaining) for order in replayed.orders] == [
        ("cancelled", 2),
        ("cash_denied", 2),
    ]
    assert replayed.wallet.holdings == (Position(symbol="A", shares=4),)
    assert replayed.wallet.cash.settled_cash == 40
    assert replayed.wallet.cash.pending == (CashCredit(amount=25, settles_on=date(2025, 8, 4)),)
    assert replayed.wallet.advance(date(2025, 8, 4)).cash.settled_cash == 65


def test_partial_buy_reserves_limit_for_open_shares_and_releases_only_after_cancel():
    opening = wallet(100, [("A", 5)], on=date(2025, 7, 31))
    quotes = [observation(symbol, PARTIAL_DAY) for symbol in SYMBOLS]
    sale = limit_plan("A", "sell", 3, 25)
    first_buy = limit_plan("B", "buy", 3, 30)
    second_buy = limit_plan("C", "buy", 1, 25)
    buy_fill = partial_fill(first_buy, "buy-1", 500, price=29, shares=1, remaining=2, receipt_ms=50)
    evidence = [
        order_event(sale, "activate", 100),
        partial_fill(sale, "sale-1", 200, price=25, shares=1, remaining=2),
        order_event(sale, "cancel", 300),
        order_event(first_buy, "activate", 400),
        buy_fill,
        order_event(second_buy, "activate", 600),
        order_event(first_buy, "cancel", 700),
    ]

    def replay(ms, records=evidence):
        return replay_partial_rebalance(
            opening,
            quotes,
            PARTIAL_DAY,
            intents=[sale, first_buy, second_buy],
            evidence=records,
            as_of=PARTIAL_DAY + timedelta(milliseconds=ms),
        )

    before_receipt = replay(525)
    assert before_receipt.wallet.cash.settled_cash == 100
    assert before_receipt.reserved_cash == 90
    open_order = replay(625)
    assert open_order.wallet.cash.settled_cash == 71
    assert open_order.reserved_cash == 60
    assert open_order.orders[2].status == "cash_denied"
    after_cancel = replay(725)
    assert after_cancel.reserved_cash == 0
    assert after_cancel.wallet == open_order.wallet
    assert after_cancel.wallet.holdings == (
        Position(symbol="A", shares=4),
        Position(symbol="B", shares=1),
    )
    reloaded = [type(event).model_validate_json(event.model_dump_json()) for event in evidence]
    assert replay(725, reloaded) == after_cancel
    with pytest.raises(ValueError, match="Conflicting event identifier"):
        replay(725, [*evidence, buy_fill.model_copy(update={"price": Decimal(28)})])
    with pytest.raises(ValueError, match="Fill disagrees"):
        replay(
            850,
            [*evidence, partial_fill(first_buy, "late-buy", 800, price=29, shares=1, remaining=1)],
        )


def test_excess_quantity_or_buy_before_sales_finish_never_posts_new_shares():
    opening = wallet(100, [("A", 5)], on=date(2025, 7, 31))
    quotes = [observation(symbol, PARTIAL_DAY) for symbol in SYMBOLS]
    sale = limit_plan("A", "sell", 3, 25)
    purchase = limit_plan("B", "buy", 2, 30)
    kwargs = {"intents": [sale, purchase], "as_of": PARTIAL_DAY + timedelta(seconds=1)}
    denied = replay_partial_rebalance(
        opening,
        quotes,
        PARTIAL_DAY,
        evidence=[order_event(sale, "activate", 100), order_event(purchase, "activate", 200)],
        **kwargs,
    )
    assert denied.orders[1].status == "sales_pending"
    assert denied.wallet.holdings == opening.holdings and not denied.fills
    with pytest.raises(ValueError, match="Fill disagrees"):
        replay_partial_rebalance(
            opening,
            quotes,
            PARTIAL_DAY,
            evidence=[
                order_event(sale, "activate", 100),
                partial_fill(sale, "oversold", 200, price=25, shares=4, remaining=0),
            ],
            **kwargs,
        )


def test_partial_replay_blocks_if_a_required_quote_was_unavailable():
    opening = wallet(40, [("A", 5)], on=date(2025, 7, 31), due=[(PARTIAL_DAY.date(), 5)])
    quotes = [observation(symbol, PARTIAL_DAY) for symbol in SYMBOLS if symbol != "K"]
    sale = limit_plan("A", "sell", 3, 25)
    kwargs = {"intents": [sale], "as_of": PARTIAL_DAY + timedelta(seconds=1)}
    held = replay_partial_rebalance(opening, quotes, PARTIAL_DAY, evidence=[], **kwargs)
    assert held.quote_failures == {"K": "missing"}
    assert held.wallet.holdings == opening.holdings
    assert held.wallet.cash.settled_cash == 45
    assert not held.fills and not held.orders
    with pytest.raises(ValueError, match="conflicts with the blocked decision"):
        replay_partial_rebalance(
            opening,
            quotes,
            PARTIAL_DAY,
            evidence=[order_event(sale, "activate", 100)],
            **kwargs,
        )
