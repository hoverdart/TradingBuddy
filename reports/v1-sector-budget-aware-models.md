# Budget-aware sector opening fits

Register before fitting. Use the same three sectors and fixed training
and evaluation windows as the sector transfer study. Keep the opening
features, ridge penalty and positive cutoff. For each training session,
calculate the original whole-share size from an independent $1,000
account. A zero-size or unfilled attempt has zero label. A filled,
eligible trade uses its risk-sized dollar outcome and per-order fees.

Score all three fits without refitting. Replay directly in the existing
stateful account runner, with original costs and independent cash
and always-attempt controls. Require positive net, superior net per
trade to always attempt and no terminal halt in both approved splits.
Apply the study to all three sectors, without choosing symbols based
on results. Exclude the later, forward and original holdout windows.

## Results

| Symbol | Exploration net (closed trades) | Validation net (closed trades) |
|---|---:|---:|
| XLV | −$2.09 (1) | $0.00 (0) |
| XLK | +$1.55 (8) | −$4.16 (7) |
| XLE | −$0.21 (1) | $0.00 (0) |

All candidate accounts completed both windows without a terminal
halt. No fit passed. XLK's ordinary one-share training recipe had
earlier earned +$0.54 on seven validation closes. The budget-aware
fit closed the same number of trades and turned validation negative.
Accounting for share constraints in training did not produce a
more profitable strategy here. Fit and replay artifacts are under
`data/v1-sector-budget-aware-models/`.
