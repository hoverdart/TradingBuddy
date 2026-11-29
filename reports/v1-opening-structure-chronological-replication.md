# Chronological replication of the opening-structure model recipe

Register before fitting on the 2020–2022 window. Fit the same ten-feature
ridge recipe to earlier stop-aware one-share outcomes. Use no threshold,
feature, or parameter search. Score the entire following 2022–2024 window
with the fitted coefficients frozen. Skip sessions with unavailable
feature inputs, and apply the existing opening-range stop account replay
for decisions with positive predicted net. The always-attempt arm uses the
same feature-eligible dates, while cash is the zero baseline. Each starts
at $1,000. Sizing, settlement and execution stay fixed.

This tests whether the modeling recipe transfers to an earlier
chronological split. The scoring period has served as training or research
for other experiments and is not a fresh holdout. Report the registered
portfolio gate and trade counts. Do not replace the forward model.

## Results

The fit used 499 eligible sessions from October 1, 2020 to September 29,
2022. It scored 495 dates in the 501-session following window. No fitted
scores exceeded zero, so the model finished at $0.00 without an entry.
Cash also finished at $0.00. The always-attempt control lost $30.99 over
46 closed trades and hit its drawdown halt after 53 sessions.

The recipe did not reproduce the positive trading result in this
chronological replication. It supplied no profitability evidence.
The fit, predictions, and portfolio event ledger are under
`data/v1-opening-structure-chronological-replication/`. There was no
change to the forward model or original holdout.
