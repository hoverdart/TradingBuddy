"""Calendar-aligned, offline four-sleeve total-return and cash accounting."""

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Market:
    closes: pd.DataFrame
    sizing: pd.DataFrame
    fills: pd.DataFrame
    cash_factor: pd.Series
    splits: pd.DataFrame
    dividends: pd.DataFrame
    payments: dict


def decisions(market):
    # The loader requires the complete XNYS index, including shortened sessions.
    factors = market.splits * (market.closes + market.dividends) / market.closes.shift()
    wealth = factors.iloc[1:].cumprod(skipna=False)
    months = market.closes.index.to_period("M")
    index = pd.Series(market.closes.index, index=months).groupby(level=0).last()
    values = wealth.reindex(index).set_axis(index.index)
    cash = market.cash_factor.cumprod().reindex(index).set_axis(index.index)
    ratios = values.div(values.shift(12)).div(cash / cash.shift(12), axis=0)
    ratios.index = ratios.index + 1
    return ratios


def simulate(market, start, end, targets, bps, initial):
    names = list(market.closes)
    idx = market.closes.loc[start:end].index
    if not len(idx):
        raise ValueError("No sessions in evaluation")
    cash = initial
    shares = np.zeros(len(names))
    contributions = np.zeros(len(names))
    receivable = defaultdict(float)
    costs = interest = turnover = 0.0
    prev_nav = initial
    last_values = shares.copy()
    prev_month = None
    rows = []
    for i, day in enumerate(idx):
        oldshares = shares.copy()
        shares *= market.splits.loc[day].values
        entitlement = shares * market.dividends.loc[day].values
        for j in np.flatnonzero(entitlement):
            payable = market.payments[day, names[j]]
            receivable[payable] += entitlement[j]
        earned = cash * (market.cash_factor.at[day] - 1) if i else 0.0
        cash += earned
        interest += earned
        for date in list(receivable):
            if date <= day:
                cash += receivable.pop(date)
        flow = np.zeros(len(names))
        month = day.to_period("M")
        if month != prev_month:
            weights = np.asarray(targets.loc[month], dtype=float)
            if not (
                np.isfinite(weights).all() and min(weights) >= 0 and weights.sum() <= 1 + 1e-12
            ):
                raise ValueError("Unavailable decision or invalid weights")
            sizing = market.sizing.loc[day].values
            fills = market.fills.loc[day].values
            if not all((np.isfinite(p) & (p > 0)).all() for p in (sizing, fills)):
                raise ValueError("Missing executable mark")
            quantity = weights * (cash + shares @ sizing) / sizing - shares
            sale = np.minimum(quantity, 0)
            buy = np.maximum(quantity, 0)
            rate = bps / 10000
            sale_flow = sale * fills * (1 - rate)
            cash -= sale_flow.sum()
            needed = buy @ fills * (1 + rate)
            buy *= min(1.0, cash / needed) if needed else 1.0
            flow = sale_flow + buy * fills * (1 + rate)
            cash -= (buy * fills * (1 + rate)).sum()
            shares += sale + buy
            traded = abs(sale + buy) @ fills
            turnover += traded / prev_nav
            costs += traded * rate
            prev_month = month
        values = shares * market.closes.loc[day].values
        nav = values.sum() + cash + sum(receivable.values())
        contributions += values - last_values - flow + entitlement
        if cash < -1e-7 or abs(nav - initial - interest - contributions.sum()) > 1e-6:
            raise ValueError("Portfolio cash or attribution failed to reconcile")
        rows.append(
            {
                "date": str(day.date()),
                "nav": nav,
                "cash": cash,
                "receivable": sum(receivable.values()),
                "exposure": list(values / nav),
                "prior_shares": list(oldshares),
                "shares": list(shares),
            }
        )
        prev_nav, last_values = nav, values
    navs = np.array([initial] + [r["nav"] for r in rows])
    exposures = np.array([r["exposure"] for r in rows])
    return {
        "annualized": (navs[-1] / initial) ** (12 / len(set(idx.to_period("M")))) - 1,
        "ending_wealth": navs[-1],
        "drawdown": float(max(1 - navs / np.maximum.accumulate(navs))),
        "turnover": turnover,
        "cash_interest": interest,
        "costs": costs,
        "sleeve_dollars": dict(zip(names, contributions, strict=True)),
        "mean_weights": exposures.mean(axis=0).tolist(),
        "time_invested": (exposures > 1e-12).mean(axis=0).tolist(),
        "months": len(set(idx.to_period("M"))),
        "daily": rows,
    }


def paired_blocks(left, right, initial, seed, block):
    def month_factors(arm):
        frame = pd.DataFrame(arm["daily"]).set_index("date")
        last = frame.nav.groupby(frame.index.str[:7]).last().values
        return last / np.r_[initial, last[:-1]]

    a, b = month_factors(left), month_factors(right)
    rng = np.random.default_rng(seed)
    n = len(a)
    starts = rng.integers(n, size=(2000, (n + block - 1) // block))
    draws = (starts[:, :, None] + np.arange(block)) % n
    picks = draws.reshape(2000, -1)[:, :n]
    deltas = np.prod(a[picks], axis=1) ** (12 / n) - np.prod(b[picks], axis=1) ** (12 / n)
    return np.percentile(deltas, [2.5, 50, 97.5]).tolist()
