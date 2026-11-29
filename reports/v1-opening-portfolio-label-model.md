# Opening model with portfolio-sized training labels

Register before fitting. Keep the original ten features, fixed ridge
penalty, and positive-score decision. On the 2022–2024 rows, calculate
the permitted order size from an independent $1,000 starting account
using the frozen cash, notional, planned-loss limits and fee calculation.
Use that share count for each filled training label and calculate the
sell fee per order. Zero-size or expired attempts contribute zero. This
isolates the initial sizing rule. Final evaluation uses the fully
stateful portfolio, including risk halts and settlement.

Run exploration and validation directly through the existing portfolio
runner. Require net above cash, higher net per closed trade than always
attempt, and no terminal halt or unresolved exit on both splits.
Keep later, forward and original holdout data outside scope.

## Results

The challenger finished at −$0.74 on four exploration trades and
$0.00 without an attempt on validation. It completed both windows
without a terminal halt. Both always-attempt controls hit drawdown
halts, losing $30.07 in exploration and $29.16 in validation. The
challenger failed the positive-net criterion in both windows.
Training on the initial risk-sized dollar outcome did not resolve
the validation sparsity. The fit and traces are local under
`data/v1-opening-portfolio-label-model/`.
