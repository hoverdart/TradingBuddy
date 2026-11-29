"""Sequential, stateful dollar attribution for a registered set of long opportunities."""

from dataclasses import dataclass
from decimal import Decimal

from buddycore.accounting import CashAccount
from buddycore.risk import EntryLimits, EntryRequest, size_entry
from tradingbuddy.research.resting_account import ZERO
from tradingbuddy.strategies.mandate import sell_fee

D = Decimal
STRESS = D("0.0005")
STAGES = (
    "one_share",
    "aligned_dates",
    "matched_quantity",
    "resting_entry",
    "stop_or_scheduled",
    "account_costs",
    "portfolio_risk",
)
TOL = D("1e-20")


@dataclass
class Opportunity:
    day: str
    ask: Decimal | None
    bid: Decimal | None
    cap: Decimal | None
    stop: Decimal | None
    entry_time: str | None
    exit_low: Decimal | None
    exit_reason: str | None
    evidence: dict


def close_row(buy, sale, shares, reason):
    fee = sell_fee(sale, shares)
    return {
        "buy": buy,
        "sale": sale,
        "shares": shares,
        "fees": fee,
        "reason": reason,
        "net": (sale - buy) * shares - fee,
        "closed": True,
    }


def counterfactual(op, stage, equity, rate):
    from datetime import date

    def skip(reason):
        return {"reason": reason, "net": ZERO, "shares": 0, "fees": ZERO, "closed": False}

    if stage < 4 and (op.ask is None or op.bid is None):
        return skip("unmatched_quote")
    if stage >= 1 and (op.cap is None or op.stop is None or op.stop >= op.cap):
        return skip("ineligible_opening")
    shares = 1
    if stage >= 2:
        account = CashAccount(session_date=date.fromisoformat(op.day), settled_cash=equity)
        maximum = max(1, int(equity // op.cap))
        shares = size_entry(
            account,
            EntryRequest(
                shares=maximum,
                entry_price=op.cap,
                stop_price=op.stop,
                estimated_entry_fees=0,
                estimated_round_trip_fees=sell_fee(op.cap, maximum),
            ),
            EntryLimits(
                session_open_equity=equity, notional_fraction=".30", planned_loss_fraction=".002"
            ),
        ).shares
        if not shares:
            return skip("budget")
    if stage >= 3 and op.entry_time is None:
        return skip(op.exit_reason or "entry_expired")
    buy = op.cap if stage >= 3 else op.ask * (1 + STRESS)
    if stage >= 4:
        if op.exit_low is None:
            raise ValueError(f"Unresolved counterfactual exit {op.day}")
        return close_row(
            buy, op.exit_low * (1 - (rate if stage >= 5 else STRESS)), shares, op.exit_reason
        )
    return close_row(buy, op.bid * (1 - STRESS), shares, "fixed_clock")


def reconcile(version, opportunities, rate, account, target_quote, target_net):
    by_day = {e["date"]: e for e in account["events"]}
    if len(by_day) != len(account["events"]) or len({op.day for op in opportunities}) != len(
        opportunities
    ):
        raise ValueError("Duplicate opportunity")
    if account["net"] is None or set(by_day) != {op.day for op in opportunities}:
        raise ValueError("Account endpoint or opportunity coverage unresolved")
    rows = []
    stages = []
    prior_total = None
    previous = {}
    for index, name in enumerate(STAGES):
        equity = D(1000)
        closed = 0
        for op in sorted(opportunities, key=lambda o: o.day):
            if index < 6:
                event = counterfactual(op, index, equity, rate)
            else:
                actual = by_day[op.day]
                event = {
                    **actual,
                    "closed": "net" in actual,
                    "net": D(actual.get("net", "0")),
                    "fees": D(actual.get("fees", "0")),
                }
            closed += event["closed"]
            before = equity
            equity += event["net"]
            key = f"{version}/{op.day}"
            rows.append(
                {
                    "strategy": version,
                    "session": op.day,
                    "opportunity": key,
                    "stage": name,
                    "order_id": key + "/buy" if event.get("shares", 0) else None,
                    "fill_id": key + "/buy/fill" if event["closed"] else None,
                    "exit_fill_id": key + "/sell/fill" if event["closed"] else None,
                    "stage_delta": event["net"] - previous.get(op.day, ZERO) if index else None,
                    "capital_before": before,
                    "capital_after": equity,
                    **event,
                }
            )
            previous[op.day] = event["net"]
        total = sum((e["net"] for e in rows if e["stage"] == name), ZERO)
        stages.append(
            {
                "stage": name,
                "opportunities": len(opportunities),
                "closes": closed,
                "total": total,
                "delta": total - prior_total if index else None,
            }
        )
        prior_total = total
    residual = target_net - target_quote - sum((s["delta"] for s in stages[1:]), ZERO)
    if (
        abs(stages[0]["total"] - target_quote) > TOL
        or abs(stages[-1]["total"] - target_net) > TOL
        or abs(residual) > TOL
        or account["closed_trades"] != stages[-1]["closes"]
    ):
        raise ValueError("Endpoint reconciliation exceeds tolerance")
    return {
        "strategy": version,
        "stages": stages,
        "rows": rows,
        "unexplained_residual": residual,
        "unmatched": [op.day for op in opportunities if op.ask is None or op.bid is None],
        "opportunities": {op.day: op.evidence for op in opportunities},
    }
