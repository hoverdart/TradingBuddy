# Opening model with changing signed volume

Register before fitting. Add one input per instrument to the original
ten-variable model. Compute direction-signed volume divided by total
volume separately for minutes 1–15 and 16–30. Use the second value
minus the first as the feature. Flat candle bodies contribute zero.
Use the usual causal visibility and completeness checks.

Fit the original stop-aware ridge recipe on the same 2022–2024
training rows. Require positive net and superior one-share net per
date versus always attempt in both approved splits before portfolio
replay. Keep forward, later and holdout data outside this experiment.

## Results

Ten exploration fills totaled −$0.0015 in the one-share replay.
Validation earned $0.44 on the same April 2 fill as the original
model. Exploration finished slightly negative and failed the
positive-net requirement. The challenger did not enter portfolio
replay. Reproduce with
`uv run --no-sync python data/v1-opening-volume-persistence-model/screen.py`.
