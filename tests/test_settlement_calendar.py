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
        ("2024-10-11", 1, "2024-10-15", "2024-10-14"),
        ("2024-10-14", 1, "2024-10-15", "2024-10-15"),
        ("2024-11-08", 1, "2024-11-12", "2024-11-11"),
        ("2024-11-11", 1, "2024-11-12", "2024-11-12"),
        ("2025-01-08", 1, "2025-01-09", "2025-01-10"),
        ("2025-10-10", 1, "2025-10-14", "2025-10-13"),
        ("2025-10-13", 1, "2025-10-14", "2025-10-14"),
        ("2025-11-10", 1, "2025-11-12", "2025-11-11"),
        ("2025-11-11", 1, "2025-11-12", "2025-11-12"),
        ("2026-10-09", 1, "2026-10-13", "2026-10-12"),
        ("2026-10-12", 1, "2026-10-13", "2026-10-13"),
        ("2026-11-10", 1, "2026-11-12", "2026-11-11"),
        ("2026-11-11", 1, "2026-11-12", "2026-11-12"),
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


def test_one_session_is_too_early_for_a_2019_monthly_spy_sale():
    july_1 = date(2019, 7, 1)
    july_2 = date(2019, 7, 2)
    july_3 = date(2019, 7, 3)
    evidence = published_settlement_date(july_1, as_of=datetime(2019, 7, 1, 13, 32, tzinfo=UTC))
    assert evidence is not None and evidence.settles_on == july_3
    opening = CashAccount(
        session_date=july_1,
        settled_cash=0,
        position=Position(symbol="SYNTHETIC_SPY", shares=1),
    )
    sale = opening.sell("SYNTHETIC_SPY", 1, Decimal(100), Decimal(0), evidence.settles_on)
    first_session = sale.advance(july_2)
    assert first_session.settled_cash == 0
    assert first_session.pending == sale.pending
    with pytest.raises(ValueError, match="settled cash"):
        first_session.buy("SYNTHETIC_SPY", 1, Decimal(100), Decimal(0))
    settlement = first_session.advance(july_3)
    assert settlement.pending == ()
    assert settlement.settled_cash == Decimal(100)


def test_notice_allows_synthetic_cash_release_on_a_settlement_only_day():
    trade = date(2025, 1, 8)
    notice = datetime(2025, 1, 1, 5, tzinfo=UTC)
    assert published_settlement_date(trade, as_of=notice - timedelta(microseconds=1)) is None
    evidence = published_settlement_date(trade, as_of=notice)
    assert evidence is not None
    due = evidence.settles_on
    assert due == date(2025, 1, 9)
    assert not xcals.get_calendar("XNYS").is_session(due.isoformat())
    opening = CashAccount(
        session_date=trade, settled_cash=0, position=Position(symbol="SYNTHETIC_SPY", shares=1)
    )
    sale = opening.sell("SYNTHETIC_SPY", 1, Decimal(100), Decimal(0), due)
    assert sale.advance(trade).settled_cash == 0
    assert sale.advance(due).settled_cash == Decimal(100)


@pytest.mark.parametrize(
    ("trades", "due", "known_at", "notice"),
    [
        (("2026-10-09", "2026-10-12"), "2026-10-13", "2026-09-16T04:00:00+00:00", "a9824"),
        (("2026-11-10", "2026-11-11"), "2026-11-12", "2026-10-15T04:00:00+00:00", "a9837"),
    ],
)
def test_two_trade_days_share_one_published_settlement_day(trades, due, known_at, notice):
    prior_day, bank_holiday = map(date.fromisoformat, trades)
    due_day = date.fromisoformat(due)
    published = datetime.fromisoformat(known_at)
    for trade in (prior_day, bank_holiday):
        assert published_settlement_date(trade, as_of=published - timedelta(microseconds=1)) is None
        evidence = published_settlement_date(trade, as_of=published)
        assert evidence is not None
        assert evidence.settles_on == due_day
        assert f"/{notice}/" in evidence.source_url

    account = CashAccount(
        session_date=prior_day,
        settled_cash=0,
        position=Position(symbol="SYNTHETIC_SPY", shares=2),
    )
    fees = Decimal(0)
    account = account.sell("SYNTHETIC_SPY", 1, Decimal(100), fees, due_day).advance(bank_holiday)
    account = account.sell("SYNTHETIC_SPY", 1, Decimal(110), fees, due_day)
    assert [credit.settles_on for credit in account.pending] == [due_day, due_day]
    assert account.settled_cash == 0
    with pytest.raises(ValueError, match="settled cash"):
        account.buy("SYNTHETIC_SPY", 1, Decimal(100), fees)
    released = account.advance(due_day)
    assert released.settled_cash == Decimal(210)
    assert released.pending == ()
    assert released.advance(due_day) == released


def test_anticipated_holiday_schedules_leave_exact_trade_mappings_unresolved():
    as_of = datetime(2026, 12, 4, 12, tzinfo=UTC)
    for trade in (date(2026, 12, 24), date(2026, 12, 31), date(2027, 10, 8), date(2027, 11, 10)):
        assert published_settlement_date(trade, as_of=as_of) is None
