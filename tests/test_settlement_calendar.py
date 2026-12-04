from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import exchange_calendars as xcals
import pytest

from buddycore.accounting import CashAccount, Position
from tradingbuddy.research.settlement_calendar import published_settlement_date


def test_published_dates_expose_exchange_calendar_disagreement():
    cases = (
        ("2019-10-08", 2, "2019-10-10", "2019-10-10"),
        ("2019-10-09", 2, "2019-10-11", "2019-10-11"),
        ("2019-10-10", 2, "2019-10-15", "2019-10-14"),
        ("2019-10-11", 2, "2019-10-16", "2019-10-15"),
        ("2019-10-14", 2, "2019-10-16", "2019-10-16"),
        ("2019-11-05", 2, "2019-11-07", "2019-11-07"),
        ("2019-11-06", 2, "2019-11-08", "2019-11-08"),
        ("2019-11-07", 2, "2019-11-12", "2019-11-11"),
        ("2019-11-08", 2, "2019-11-13", "2019-11-12"),
        ("2019-11-11", 2, "2019-11-13", "2019-11-13"),
        ("2025-10-10", 1, "2025-10-14", "2025-10-13"),
        ("2025-10-13", 1, "2025-10-14", "2025-10-14"),
    )
    exchange = xcals.get_calendar("XNYS")
    for trade, lag, expected, exchange_only in cases:
        as_of = datetime.fromisoformat(f"{trade}T14:32:00+00:00")
        evidence = published_settlement_date(date.fromisoformat(trade), as_of=as_of)
        assert evidence is not None
        assert evidence.settles_on.isoformat() == expected
        assert exchange.session_offset(trade, lag).date().isoformat() == exchange_only


def test_unknown_and_unpublished_dates_have_no_fallback():
    published_bound = datetime(2025, 9, 4, 4, tzinfo=UTC)
    listed_session = date(2025, 10, 10)
    assert (
        published_settlement_date(listed_session, as_of=published_bound - timedelta(microseconds=1))
        is None
    )
    evidence = published_settlement_date(listed_session, as_of=published_bound)
    assert evidence is not None
    assert evidence.available_at == published_bound
    assert "a9637.pdf" in evidence.source_url
    assert published_settlement_date(date(2025, 10, 9), as_of=published_bound) is None
    with pytest.raises(ValueError, match="timezone-aware"):
        published_settlement_date(listed_session, as_of=published_bound.replace(tzinfo=None))


def test_sale_proceeds_stay_pending_on_the_trading_only_holiday():
    friday = date(2025, 10, 10)
    monday = date(2025, 10, 13)
    tuesday = date(2025, 10, 14)
    evidence = published_settlement_date(friday, as_of=datetime(2025, 10, 10, 14, tzinfo=UTC))
    assert evidence is not None
    opening = CashAccount(
        session_date=friday,
        settled_cash="0",
        position=Position(symbol="SYNTHETIC_SPY", shares=1),
    )
    price = Decimal("100")
    fees = Decimal(0)
    sale = opening.sell("SYNTHETIC_SPY", 1, price, fees, evidence.settles_on)
    holiday = sale.advance(monday)
    assert holiday.settled_cash == 0
    assert holiday.pending == sale.pending
    with pytest.raises(ValueError, match="settled cash"):
        holiday.buy("SYNTHETIC_SPY", 1, price, fees)
    cleared = holiday.advance(tuesday)
    assert cleared.settled_cash == price
    assert cleared.pending == ()
    purchase = cleared.buy("SYNTHETIC_SPY", 1, price, fees)
    assert purchase.position == opening.position
    assert purchase.settled_cash == 0
