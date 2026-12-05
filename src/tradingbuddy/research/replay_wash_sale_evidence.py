"""Project purchase-review flags from source-verified simulated round trips."""

from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

from buddycore.contracts import utc
from buddycore.wash_sale_review import (
    NEW_YORK,
    ClassifiedDisposition,
    LotPurchase,
    PurchaseHistoryCoverage,
    review_wash_sale_window,
    whole_fill_shares,
)

if TYPE_CHECKING:
    from tradingbuddy.research.replay_evidence import SavedScenario


def _completed_history(
    account_id: str, days: tuple[date, ...], as_of: datetime
) -> PurchaseHistoryCoverage | None:
    through = min(days[-1], as_of.astimezone(NEW_YORK).date() - timedelta(days=1))
    if through < days[0]:
        return None
    visible = utc(datetime.combine(through + timedelta(days=1), time.min, NEW_YORK))
    return PurchaseHistoryCoverage(
        account_id=account_id,
        instrument_id="XLF",
        first_trade_date=days[0],
        last_trade_date=through,
        event_time=visible,
        available_at=visible,
    )


def _scenario_screen(scenario: "SavedScenario", days: tuple[date, ...], as_of: datetime) -> dict:
    count = scenario.sessions_processed
    if count is None or not 0 < count <= len(days):
        raise ValueError("wash-sale flag review requires a verified replay session count")
    account_id = ":".join(map(str, scenario.identity()))
    coverage = _completed_history(account_id, days[:count], as_of)
    evidence = scenario.execution_evidence
    by_id = {fill.fill_id: fill for fill in evidence.fills if fill.available_at <= as_of}
    attempts = {attempt.intent.client_order_id: attempt.intent for attempt in evidence.attempts}
    exits = {exit_.exit_order_id: exit_ for exit_ in evidence.exits}
    purchases = {
        fill.fill_id: LotPurchase(
            account_id=account_id,
            instrument_id=fill.symbol,
            acquisition_id=fill.fill_id,
            session_date=fill.session_date,
            event_time=fill.event_time,
            available_at=fill.available_at,
            shares=whole_fill_shares(fill),
        )
        for fill in by_id.values()
        if attempts[fill.broker_order_id].side == "buy"
    }

    sales = []
    for sale in by_id.values():
        if attempts[sale.broker_order_id].side != "sell":
            continue
        purchase_id = exits[sale.broker_order_id].entry_fill_id
        buy = by_id[purchase_id]
        if sale.price * sale.quantity - sale.fees >= buy.price * buy.quantity + buy.fees:
            continue
        disposition = ClassifiedDisposition(
            disposition_id=sale.fill_id,
            acquisition_id=purchase_id,
            account_id=account_id,
            instrument_id=sale.symbol,
            session_date=sale.session_date,
            event_time=sale.event_time,
            available_at=max(sale.available_at, buy.available_at),
            shares=whole_fill_shares(sale),
            loss_classification="loss",
        )
        review = review_wash_sale_window(
            disposition, purchases.values(), as_of=as_of, coverage=coverage
        )
        assert review is not None
        sales.append(
            {
                "sale_fill_id": sale.fill_id,
                "sold_purchase_fill_id": purchase_id,
                "sale_date_et": sale.session_date.isoformat(),
                "available_at_utc": disposition.available_at.isoformat(),
                "shares_sold": disposition.shares,
                "window_start_et": review.window_start.isoformat(),
                "window_end_et": review.window_end.isoformat(),
                "simulated_history_status": review.history_evidence,
                "purchases_to_review": [
                    {
                        "purchase_fill_id": flag.acquisition_id,
                        "trade_date_et": flag.trade_date.isoformat(),
                        "shares_to_review": flag.shares_to_review,
                        "available_at_utc": purchases[flag.acquisition_id].available_at.isoformat(),
                    }
                    for flag in review.purchases
                ],
            }
        )
    return {
        "scenario": scenario.identity(),
        "completed_simulated_history_through_et": coverage.last_trade_date.isoformat()
        if coverage is not None
        else None,
        "simulated_loss_sales": sales,
    }


def replay_wash_sale_flags(
    scenarios: list["SavedScenario"], days: tuple[date, ...], as_of: datetime
) -> dict:
    cutoff = utc(as_of)
    return {
        "scope": "same_instrument_flags_for_independent_simulated_accounts",
        "classification_basis": "original_fill_cost_and_net_sale_proceeds",
        "as_of_utc": cutoff.isoformat(),
        "scenarios": [_scenario_screen(row, days, cutoff) for row in scenarios],
    }
