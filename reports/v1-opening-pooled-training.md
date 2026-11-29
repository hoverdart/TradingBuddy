# Opening-structure model with pooled earlier training

Register before fitting. Pool the two consecutive earlier SIP research
windows, 2020–2022 and 2022–2024, for one fixed ridge fit. Use the original
ten features, stop-aware one-share labels, normalization, ridge penalty,
and strictly positive prediction rule. Build each window independently
using only its own prior close, leaving gaps unfilled. Do not tune or
reweight the two periods.

Score the existing exploration and validation windows without refitting.
Use the same one-share always-attempt comparison and positive-net gate.
A pass would be followed by portfolio replay. The existing forward
candidate and both other evaluation windows are outside this experiment.

## Results

The fit used 994 earlier eligible opportunities, 499 from the first
window and 495 from the second. It scored 328 exploration and 82
validation dates. It produced no positive scores on either split
and finished at cash's $0.00 in both. The always-attempt controls
finished at −$39.55 and −$11.03. Pooling did not pass the positive-net
gate or demonstrate broader applicability of the strategy recipe.
The fit, hashes, and predictions are under
`data/v1-opening-pooled-training/`.
