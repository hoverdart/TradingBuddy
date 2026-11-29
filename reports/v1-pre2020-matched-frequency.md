# Matched weekly activity in the pre-2020 replication

Register before drawing. Use the combined model's 2018–2020 eligible
dates and match its attempt count in each ISO week. Draw 256
schedules uniformly with replacement, seed 20261128. Run independent
$1,000 accounts under the original spread, slippage, sizing and risk
rules. Use the combined model as the primary diagnostic because the
signed-volume model shared 19 of its 21 closes. Describe the median,
trade counts and fraction above the original model. Weekly activity
is known retrospectively. This uses only the examined replication
window.

## Results

The combined model finished at −$10.14 over 21 closed trades. The
matched schedules had a median of −$9.86 over a median of 20
trades. Of the 256 schedules, 135 (52.7%) matched or beat the
model and 56 (21.9%) finished positive. Two controls hit drawdown
halts. Both are included at their realized terminal net.

The model did not beat the typical schedule with its weekly activity.
Its advantage over always-attempt in this period therefore supplies
little evidence that its day selection was useful. Reproduce with
`uv run --no-sync python data/v1-pre2020-opening-replication/matched_frequency.py`.
