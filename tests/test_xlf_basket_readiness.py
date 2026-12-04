from datetime import UTC, date, datetime, timedelta

import pytest

from tradingbuddy.research.xlf_basket_readiness import (
    REFERENCES,
    BasketQuoteEvidence,
    BasketReferenceEvidence,
    check_basket_readiness,
)

SESSION = date(2026, 12, 4)
PRIOR = date(2026, 12, 3)
CUTOFF = datetime(2026, 12, 4, 15, tzinfo=UTC)
WINDOW = timedelta(seconds=5)
MINUTE = timedelta(minutes=1)
MILLISECOND = timedelta(milliseconds=1)


def quote(symbol, feed, *, event=CUTOFF - WINDOW, available=CUTOFF, **changes):
    data = {
        "symbol": symbol,
        "feed": feed,
        "session_date": SESSION,
        "basis": "local_receipt",
        "event_time": event,
        "received_at": available,
        "available_at": available,
        "source_sha256": "a" * 64,
        "bid": "100",
        "ask": "101",
    }
    return BasketQuoteEvidence(**(data | changes))


@pytest.fixture
def received_quotes():
    return (
        quote("JPM", "sip"),
        quote("XLF", "sip"),
        quote("XAFZ6", "fixture-cme"),
        quote("GBP/USD", "fixture-fx"),
    )


@pytest.fixture
def references():
    return tuple(
        BasketReferenceEvidence(
            kind=kind,
            effective_date=PRIOR,
            verified=True,
            source_sha256="b" * 64,
            event_time=CUTOFF - MINUTE,
            available_at=CUTOFF - MINUTE,
        )
        for kind in REFERENCES
    )


def check(quotes, references, as_of=CUTOFF):
    return check_basket_readiness(
        equities=("JPM",),
        equity_feed="sip",
        futures_contract="XAFZ6",
        futures_feed="fixture-cme",
        fx_feed="fixture-fx",
        quotes=quotes,
        references=references,
        as_of=as_of,
        max_quote_age=WINDOW,
    )


def test_all_declared_marks_and_prior_session_references_can_clear_the_fixture(
    received_quotes, references
):
    assert check(received_quotes, references).ready
    before = check(received_quotes, references, CUTOFF - MILLISECOND)
    assert not before.ready
    assert before.blockers == tuple((item.symbol, "no_visible_quote") for item in received_quotes)
    with pytest.raises(ValueError, match="regular session"):
        check(received_quotes, references, CUTOFF - timedelta(hours=1))


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"symbol": "XAFH7"}, "no_visible_quote"),
        ({"feed": "public-delayed"}, "no_visible_quote"),
        ({"basis": "delayed_reference"}, "decision_time_quote_unverified"),
        ({"basis": "vendor_timestamp", "received_at": None}, "decision_time_quote_unverified"),
        ({"event_time": CUTOFF - WINDOW - MILLISECOND}, "stale_quote"),
        ({"session_date": PRIOR}, "quote_session_mismatch"),
        ({"bid": "102"}, "invalid_quote"),
    ],
)
def test_wrong_future_contract_feed_or_clock_cannot_clear(
    received_quotes, references, changes, expected
):
    *stocks, future, fx = received_quotes
    changed = BasketQuoteEvidence.model_validate(future.model_dump() | changes)
    assert check((*stocks, changed, fx), references).blockers == (("XAFZ6", expected),)


def test_late_receipt_cannot_change_an_earlier_decision(received_quotes, references):
    *stocks, future, fx = received_quotes
    late = quote("XAFZ6", future.feed, event=CUTOFF, available=CUTOFF + MILLISECOND)
    earlier = tuple(
        quote(item.symbol, item.feed, event=CUTOFF - timedelta(seconds=1)) for item in (*stocks, fx)
    )
    assert check(earlier, references) == check((*earlier, late), references)
    assert check(earlier, references).blockers == (("XAFZ6", "no_visible_quote"),)
    assert check((*earlier, late), references, CUTOFF + MILLISECOND).ready


def test_newest_crossed_or_conflicting_quote_blocks_instead_of_using_older_quote(
    received_quotes, references
):
    crossed = quote("XAFZ6", "fixture-cme", event=CUTOFF - MILLISECOND, bid="102")
    assert check((*received_quotes, crossed), references).blockers == (("XAFZ6", "invalid_quote"),)
    competing = crossed.model_copy(update={"bid": received_quotes[2].bid})
    assert check((*received_quotes, crossed, competing), references).blockers == (
        ("XAFZ6", "conflicting_latest_quotes"),
    )


def test_prior_date_position_identity_and_cash_reconciliation_are_independent(
    received_quotes, references
):
    holdings, shares, futures, money_market, _ = references
    older = futures.model_copy(update={"effective_date": date(2026, 9, 30)})
    unresolved = money_market.model_copy(update={"verified": False})
    inputs = (holdings, shares, older, unresolved)
    late_cash = references[-1].model_copy(update={"available_at": CUTOFF + MILLISECOND})
    assert check(received_quotes, (*inputs, late_cash)).blockers == (
        ("futures_position", "reference_date_mismatch"),
        ("money_market_nav", "reference_unverified"),
        ("cash_and_margin", "no_visible_reference"),
    )
