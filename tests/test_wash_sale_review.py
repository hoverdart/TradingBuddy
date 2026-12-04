from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from buddycore.accounting import CashAccount
from buddycore.contracts import Fill, OrderIntent
from buddycore.ledger import FillLedger
from buddycore.wash_sale_review import (
    ClassifiedDisposition,
    LotPurchase,
    PurchaseHistoryCoverage,
    review_wash_sale_window,
)

EASTERN = ZoneInfo("America/New_York")
SALE = date(2026, 2, 4)
WINDOW_START = date(2026, 1, 5)
WINDOW_END = date(2026, 3, 6)
WINDOW_CLOSED = datetime(2026, 3, 7, 5, tzinfo=UTC)
ONE_DAY = timedelta(days=1)
ONE_US = timedelta(microseconds=1)


def at(day, hour=10):
    return datetime.combine(day, time(hour), EASTERN).astimezone(UTC)


def purchase(
    identifier, day, *, shares=1, hour=10, account="fixture-account", instrument="sample-etf"
):
    event = at(day, hour)
    return LotPurchase(
        acquisition_id=identifier,
        session_date=day,
        event_time=event,
        available_at=event + timedelta(seconds=2),
        account_id=account,
        instrument_id=instrument,
        shares=shares,
    )


def disposition(*, loss="loss", shares=2):
    event = at(SALE)
    return ClassifiedDisposition(
        acquisition_id="original",
        disposition_id="sample-disposition",
        session_date=SALE,
        event_time=event,
        available_at=event + timedelta(minutes=2),
        account_id="fixture-account",
        instrument_id="sample-etf",
        shares=shares,
        loss_classification=loss,
    )


def test_flags_both_inclusive_calendar_endpoints_after_observed_receipt():
    sale = disposition()
    start = purchase("day-minus-30", WINDOW_START)
    end = purchase("day-plus-30", WINDOW_END)
    same_day = purchase("same-day", SALE, hour=11)
    rows = (
        purchase("before-window", WINDOW_START - ONE_DAY),
        start,
        same_day,
        end,
        purchase("after-window", WINDOW_END + ONE_DAY),
        purchase("other-account", SALE, account="different-account"),
        purchase("other-instrument", SALE, instrument="different-etf"),
    )
    assert review_wash_sale_window(sale, rows, as_of=sale.available_at - ONE_US) is None
    initial = review_wash_sale_window(sale, rows, as_of=sale.available_at)
    assert initial.history_evidence == "window_open"
    assert [flag.acquisition_id for flag in initial.purchases] == ["day-minus-30"]
    before_last = review_wash_sale_window(sale, rows, as_of=end.available_at - ONE_US)
    at_last = review_wash_sale_window(sale, rows, as_of=end.available_at)
    assert [flag.acquisition_id for flag in before_last.purchases] == ["day-minus-30", "same-day"]
    assert [flag.acquisition_id for flag in at_last.purchases] == [
        "day-minus-30",
        "same-day",
        "day-plus-30",
    ]
    assert (at_last.window_start, at_last.window_end) == (WINDOW_START, WINDOW_END)


def test_checks_lot_identity_and_keeps_duplicate_evidence_idempotent():
    sale = disposition()
    original = purchase("original", SALE, shares=3, hour=9)
    result = review_wash_sale_window(sale, [original, original], as_of=sale.available_at)
    assert [(flag.acquisition_id, flag.shares_to_review) for flag in result.purchases] == [
        ("original", 1)
    ]
    all_sold = review_wash_sale_window(disposition(shares=3), [original], as_of=sale.available_at)
    assert all_sold.purchases == ()
    with pytest.raises(ValueError, match="original purchase lot"):
        review_wash_sale_window(disposition(shares=4), [original], as_of=sale.available_at)

    revised = LotPurchase.model_validate(
        {
            **original.model_dump(),
            "shares": 4,
            "available_at": sale.available_at + ONE_US,
        }
    )
    assert review_wash_sale_window(sale, [original, revised], as_of=sale.available_at) == result
    with pytest.raises(ValueError, match="Conflicting purchase lot evidence"):
        review_wash_sale_window(sale, [original, revised], as_of=revised.available_at)


def test_exposes_coverage_only_after_local_window_close_and_attestation_receipt():
    sale = disposition()
    coverage = PurchaseHistoryCoverage(
        account_id=sale.account_id,
        instrument_id=sale.instrument_id,
        first_trade_date=WINDOW_START,
        last_trade_date=WINDOW_END,
        event_time=WINDOW_CLOSED,
        available_at=WINDOW_CLOSED + timedelta(seconds=10),
    )
    before_midnight = review_wash_sale_window(
        sale, [], as_of=WINDOW_CLOSED - ONE_US, coverage=coverage
    )
    after_midnight = review_wash_sale_window(sale, [], as_of=WINDOW_CLOSED, coverage=coverage)
    assert before_midnight.history_evidence == "window_open"
    assert after_midnight.history_evidence == "history_unverified"
    accounted = review_wash_sale_window(sale, [], as_of=coverage.available_at, coverage=coverage)
    assert accounted.history_evidence == "covered"
    assert accounted.purchases == ()
    shortened = coverage.model_copy(update={"first_trade_date": WINDOW_START + ONE_DAY})
    assert (
        review_wash_sale_window(
            sale, [], as_of=coverage.available_at, coverage=shortened
        ).history_evidence
        == "history_unverified"
    )


def test_only_supplied_loss_classification_can_trigger_the_review():
    same_day = purchase("other", SALE, hour=9)
    unknown = disposition(loss="unknown")
    nonloss = disposition(loss="nonloss")
    unresolved = review_wash_sale_window(unknown, [same_day], as_of=unknown.available_at)
    excluded = review_wash_sale_window(nonloss, [same_day], as_of=nonloss.available_at)
    assert unresolved.history_evidence == "loss_unresolved" and not unresolved.purchases
    assert excluded.history_evidence == "not_applicable" and not excluded.purchases

    with pytest.raises(ValueError, match="New York event date"):
        LotPurchase.model_validate({**same_day.model_dump(), "session_date": SALE + ONE_DAY})


def test_offline_postings_can_supply_lot_evidence_without_inferred_classification():
    ledger = FillLedger(CashAccount(session_date=SALE, settled_cash=1000))
    scope = {"account_id": "fixture-account", "instrument_id": "sample-etf"}

    def apply(side, sequence, price):
        event = at(SALE) + timedelta(minutes=sequence)
        identity = f"order-{sequence}"
        intent = OrderIntent(
            event_time=event,
            available_at=event,
            session_date=SALE,
            symbol="SYNTHETIC_ETF",
            client_order_id=identity,
            decision_id=identity,
            risk_id=identity,
            side=side,
            mode="replay",
            notional=None,
            quantity=2,
            order_type="market",
            price_constraint=None,
            status="proposed",
            submission_deadline=event + timedelta(seconds=3),
        )
        fill = Fill(
            event_time=event + timedelta(seconds=1),
            available_at=event + timedelta(seconds=2),
            session_date=SALE,
            fill_id=f"fill-{sequence}",
            broker_order_id=identity,
            symbol=intent.symbol,
            quantity=2,
            price=price,
            fees=0,
            quote_at_decision=None,
            quote_at_submission=None,
            quote_at_fill=None,
            slippage=None,
            remaining_quantity=0,
        )
        return ledger.apply(intent, fill)

    entry, exit_posting, reentry = (apply("buy", 1, 100), apply("sell", 2, 98), apply("buy", 3, 99))
    original = LotPurchase.from_posting(entry, **scope)
    replacement = LotPurchase.from_posting(reentry, **scope)
    classified_at = reentry.fill.available_at + timedelta(seconds=1)
    disposition = ClassifiedDisposition.from_posting(
        exit_posting,
        lot=original,
        **scope,
        loss_classification="loss",
        classification_available_at=classified_at,
    )
    assert (
        review_wash_sale_window(disposition, [original, replacement], as_of=classified_at - ONE_US)
        is None
    )
    report = review_wash_sale_window(disposition, [original, replacement], as_of=classified_at)
    assert [(item.acquisition_id, item.shares_to_review) for item in report.purchases] == [
        (reentry.fill.fill_id, 2)
    ]
    with pytest.raises(ValueError, match="disagrees with the supplied purchase lot"):
        ClassifiedDisposition.from_posting(
            exit_posting,
            lot=original,
            account_id="another-account",
            instrument_id="sample-etf",
            loss_classification="loss",
            classification_available_at=classified_at,
        )
