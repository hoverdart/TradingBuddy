from datetime import UTC, date, datetime, timedelta

import pytest

from buddycore.accounting import CashAccount, CashCredit, Position
from buddycore.contracts import MarketObservation, OrderIntent, Quote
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
