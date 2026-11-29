# Opening-structure portfolio risk audit

Register before calculation. Reconstruct marked equity for each closed
primary model trade on the existing three examined windows using the
visible minute closes. Compare planned loss at the original cap and stop
plus estimated sell fees with the 0.20% account budget and actual loss.
Reconcile closing equity with the original report. Report peak-to-trough
drawdown, largest realized loss, and any loss exceeding planned risk.
This is a descriptive audit, with all position sizes and decisions held
fixed. The original holdout and prospective data are outside scope.

## Results

| Window | Peak-to-trough drawdown | Largest realized loss | Losses over planned amount | Losses over account budget |
|---|---:|---:|---:|---:|
| Exploration | 0.447% | −$1.73 | 4 | 0 |
| Validation | 0.152% | None | 0 | 0 |
| Later historical | 0.612% | −$2.23 | 3 | 1 |

All 15 trades fit the 0.20% planned-loss budget at entry. Seven realized
losses exceeded the trade-specific plan and one exceeded the account's
0.20% budget. The stop uses a completed close and a later execution
minute, so the budget is a sizing rule rather than a guaranteed loss
limit. The risk reconstruction reconciled to all three account totals.
Minute marks do not measure intraminute drawdown. The runnable audit
and per-trade checks live under `data/v1-opening-structure-risk-audit/`.

## Protective stop loss attribution

Register before computing. Use the combined model's saved closes
in exploration, validation, later historical replay, and the
2018–2020 chronological recipe replication. For protective-stop
trades, reconcile the difference between planned and realized
loss into the snap below the stop by detection, the next two
minutes' close movement, the exit-minute low versus close, modeled
spread/slippage, and fee difference. Recompute entry equity and
the planned loss budget on every recorded close. No decisions or
fills change.

Across 18 stop exits, realized loss exceeded the original plans
by $7.31 in aggregate. The amount below the stop at detection
contributed $2.38, the exit low versus its close $3.41, and modeled
spread and slippage $2.58. In aggregate, prices recovered $1.05
between detection and execution close. Fee differences were zero.

Four stops exceeded the account-specific entry budget. The
largest, March 18, 2020, lost $2.83 against a $1.77 trade plan
and $1.98 account budget. Of its $1.06 excess over plan, $0.42
was already present at detection and another $0.49 came from
the subsequent close movement. The components reconcile to
each saved stop outcome and all four account totals.

Reproduce with
`uv run --no-sync python data/v1-opening-structure-risk-audit/stop_attribution.py`.
