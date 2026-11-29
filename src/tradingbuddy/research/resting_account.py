"""Offline portfolio evaluation of the registered stabilization rule."""

from datetime import timedelta
from decimal import Decimal

from buddycore.accounting import CashAccount
from buddycore.contracts import Fill, OrderIntent
from buddycore.ledger import FillLedger
from buddycore.risk import EntryLimits, EntryRequest, size_entry
from tradingbuddy.strategies.mandate import SessionRisk, cash_equity, entry_price_cap, sell_fee

ONE = Decimal(1)
ZERO = Decimal(0)
MINUTE = timedelta(minutes=1)


def dec(value):
    return Decimal(str(value))


def intent(day, at, side, shares, cap=None):
    return OrderIntent(
        event_time=at,
        available_at=at,
        session_date=day,
        client_order_id=f"{day}:{side}",
        decision_id=f"{day}:{side}",
        risk_id=f"{day}:{side}",
        mode="replay",
        symbol="XLF",
        side=side,
        notional=None,
        quantity=shares,
        order_type="limit" if side == "buy" else "market",
        price_constraint=cap,
        status="proposed",
        submission_deadline=at + (31 if side == "buy" else 3) * MINUTE,
    )


def fill(ledger, order, at, price, fees):
    return ledger.apply(
        order,
        Fill(
            event_time=at,
            available_at=at,
            session_date=order.session_date,
            fill_id=order.client_order_id,
            broker_order_id=order.client_order_id,
            symbol=order.symbol,
            quantity=order.quantity,
            price=price,
            fees=fees,
            quote_at_decision=None,
            quote_at_submission=None,
            quote_at_fill=None,
            slippage=None,
            remaining_quantity=0,
        ),
    ).account


def visible(bars, at):
    if at not in bars.index:
        return None
    bar = bars.loc[at]
    return bar if bar.volume > 0 and bar.available_at <= at else None


def run(calendar, bars, signals, rate):
    first = calendar.index[0].date()
    account = CashAccount(session_date=first, settled_cash=1000)
    ledger = FillLedger(account)
    prior_risk = None
    terminal = None
    closed = 0
    events = []
    states = []
    peak = Decimal(1000)
    drawdown = ZERO

    def mark(value):
        nonlocal peak, drawdown
        risk.mark(value)
        peak = max(peak, value)
        drawdown = max(drawdown, (peak - value) / peak)

    def state():
        return {
            "settled": account.settled_cash,
            "unsettled": sum((credit.amount for credit in account.pending), ZERO),
            "shares": account.position.shares if account.position else 0,
            "equity": cash_equity(account) if account.position is None else None,
            "terminal": terminal,
        }

    for session, timing in calendar.iterrows():
        day = session.date()
        account = account.advance(day)
        day_state = {"date": str(day), "selected": str(day) in signals, **state()}
        states.append(day_state)
        if terminal:
            if str(day) in signals:
                events.append({"date": str(day), "reason": "terminal_skip", "terminal": terminal})
            continue
        equity = cash_equity(account)
        risk = SessionRisk.start(day, equity, prior_risk, False)
        mark(equity)
        if risk.halt in ("weekly_halt", "drawdown_halt"):
            terminal = risk.halt
            day_state.update(state())
            continue
        prior_risk = risk.carry
        if str(day) not in signals:
            continue
        opening = timing["open"]
        decision = opening + 30 * MINUTE
        decision_bar = visible(bars, decision)
        if decision_bar is None or not risk.entry_allowed(decision):
            events.append({"date": str(day), "reason": "entry_ineligible"})
            continue
        cap = entry_price_cap(dec(decision_bar.close))
        history = [visible(bars, opening + n * MINUTE) for n in range(1, 31)]
        if any(bar is None for bar in history):
            events.append({"date": str(day), "reason": "missing_opening_range"})
            continue
        stop = min(dec(bar.low) for bar in history)
        if stop >= cap:
            events.append({"date": str(day), "reason": "invalid_stop"})
            continue
        max_shares = max(1, int(account.settled_cash // cap))
        shares = size_entry(
            account,
            EntryRequest(
                shares=max_shares,
                entry_price=cap,
                stop_price=stop,
                estimated_entry_fees=0,
                estimated_round_trip_fees=sell_fee(cap, max_shares),
            ),
            EntryLimits(
                session_open_equity=equity, notional_fraction="0.30", planned_loss_fraction="0.002"
            ),
        ).shares
        if not shares:
            events.append({"date": str(day), "reason": "budget"})
            continue
        order = intent(day, decision, "buy", shares, cap)
        event = {
            "date": str(day),
            "decision": decision.isoformat(),
            "cap": str(cap),
            "stop": str(stop),
            "shares": shares,
            "active_from": (opening + 31 * MINUTE).isoformat(),
            "expires": (opening + 60 * MINUTE).isoformat(),
            "order": order.client_order_id,
            "cash_before": str(account.settled_cash),
            "decision_close": str(decision_bar.close),
        }
        buy_at = None
        for offset in range(32, 61):
            cutoff = opening + offset * MINUTE
            observation = visible(bars, cutoff)
            if observation is None:
                event["missing_minute"] = cutoff.isoformat()
                break
            if dec(observation.low) * (ONE + rate) < cap:
                account = fill(ledger, order, cutoff, cap, ZERO)
                event.update(entry_low=str(observation.low), entry_basis="bar_inferred")
                buy_at = cutoff
                mark(cash_equity(account) + shares * dec(observation.close))
                break
        if buy_at is None:
            events.append(
                {
                    **event,
                    "reason": "missing_entry" if "missing_minute" in event else "entry_expired",
                }
            )
            continue
        latest = timing["close"] - 7 * MINUTE
        at = buy_at
        reason = None
        while at <= latest:
            obs = visible(bars, at)
            if obs is None:
                break
            close = dec(obs.close)
            mark(cash_equity(account) + shares * close)
            if risk.halt:
                reason = risk.halt
            elif at > buy_at and close <= stop:
                reason = "protective_stop"
            elif at == latest:
                reason = "scheduled"
            if reason:
                break
            at += MINUTE
        execution = at + 2 * MINUTE
        intermediate = visible(bars, at + MINUTE)
        exit_bar = visible(bars, execution)
        if reason is None or intermediate is None or exit_bar is None:
            terminal = "unresolved_exit"
            events.append({**event, "reason": terminal, "entry_fill": buy_at.isoformat()})
            day_state.update(state())
            continue
        mark(cash_equity(account) + shares * dec(intermediate.close))
        price = dec(exit_bar.low) * (ONE - rate)
        fees = sell_fee(price, shares)
        account = fill(ledger, intent(day, at, "sell", shares), execution, price, fees)
        mark(cash_equity(account))
        prior_risk = risk.carry
        closed += 1
        events.append(
            {
                **event,
                "reason": reason,
                "sale": str(price),
                "fees": str(fees),
                "exit_order": f"{day}:sell",
                "exit_decision": at.isoformat(),
                "exit_low": str(exit_bar.low),
                "trigger_close": str(obs.close),
                "entry_fill": buy_at.isoformat(),
                "exit_fill": execution.isoformat(),
                "stop": str(stop),
                "cap": str(cap),
                "net": str((price - cap) * shares - fees),
                "settles_on": str(account.pending[-1].settles_on),
            }
        )
        if risk.halt in ("weekly_halt", "drawdown_halt"):
            terminal = risk.halt
        day_state.update(state())
    net = cash_equity(account) - Decimal(1000) if account.position is None else None
    if net is not None:
        assert abs(net - sum((dec(e["net"]) for e in events if "net" in e), ZERO)) < Decimal(
            "1e-20"
        )
    return {
        "net": net,
        "terminal": terminal,
        "processed": len(states),
        "states": states,
        "max_drawdown": drawdown,
        "ending_equity": states[-1]["equity"],
        "closed_trades": closed,
        "net_per_trade": net / closed if net is not None and closed else None,
        "events": events,
    }
