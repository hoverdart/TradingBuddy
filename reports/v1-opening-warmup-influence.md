# Influence of the opening model's warm-up block

Register before recomputing. Contrast the original 495 training rows
with the 475-row matched-sample fit. Omit each of the 20 early rows
one at a time, refit with the same ridge recipe and record the
decision on the nine originally selected exploration and validation
dates. Then omit the block together. This identifies influence
conditional on the original set of decisions. It does not pick
training dates for a new strategy. No later or holdout data.

## Results

Removing the full early block flipped all nine original decisions
to skip. Removing October 13, 2022 alone flipped six. Its influence
was the largest among the 20 predetermined omissions. Four other
single omissions removed one or two decisions each, and 15 removed
none. The early block's mean one-share label was +$0.016, compared
with −$0.095 for the retained training rows.

The warm-up effect is concentrated partly in one session. The audit
does not identify which training period should be favored. Reproduce
with `uv run --no-sync python data/v1-opening-warmup-influence/audit.py`.
