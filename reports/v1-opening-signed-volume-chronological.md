# Earlier chronological replication of signed opening volume

Register before fitting. Apply the fixed twelve-feature signed-volume
recipe, with the same ridge penalty, positive score rule and stop-aware
labels, to 2020–2022 training outcomes. Score the immediately following
2022–2024 window without refitting. Compare independent portfolios
for the challenger, always-attempt and cash using the original rules.
Advance on this diagnostic only if net is positive, net per closed
trade exceeds always-attempt and the candidate has no terminal halt.
The evaluation window has been used for other work. This tests
chronological transfer of the recipe and supplies no independent
confirmation. Do not read the original holdout or forward archive.

## Results

The model fit 499 earlier rows and scored 495 eligible dates in the
following 501-session window. It generated zero entry attempts.
Both the model and cash finished at $0.00. Always-attempt closed 46
trades, lost $30.99 and hit its drawdown halt after 53 sessions.
The challenger did not pass this replication and reproduced the
original ten-feature recipe's zero-entry result. Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-chronological/replicate.py`.

## Fit comparison

The earlier intercept was −$0.098 per share versus −$0.090 in the
registered fit. Its strongest feature contribution in the earlier
test was +$0.047, leaving the best score at −$0.051. Substituting the
later intercept while holding feature contributions fixed would
still leave the best score at −$0.043.

After moving the slope vectors onto the same feature scales, eight
of twelve coefficients changed sign and their cosine similarity was
−0.73. XLF signed volume itself switched from positive to negative,
while the SPY signed-volume coefficient stayed negative. These fitted
relationships are sensitive to the training period. The intercept
difference alone cannot account for the earlier fit's inactivity.
The audit reads only saved fits and scores. Reproduce with
`python3 data/v1-opening-signed-volume-fit-transfer/audit.py`.
