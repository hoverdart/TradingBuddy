# Opening-structure training stability audit

Register before resampling. Rebuild the original 495 earlier training
rows using the frozen feature and outcome definitions. Draw the same
number of ISO-week blocks with replacement 1,000 times using seed
20261128, drawing whole weeks to retain within-week dependence.
Each draw uses the original normalization, ridge penalty, and decision
threshold. Score only the frozen model's selected exploration and
validation dates, and report positive-score frequency and central 95%
prediction ranges. This is a conditional sensitivity measure, not a
confidence interval or a replacement model. No later or reserved
bars are used during this audit.

## Results

The rebuilt model reproduced the frozen coefficients and all nine
selected scores. Across 1,000 weekly refits, positive-score frequency
ranged from 46.8% to 80.5% on the eight exploration selections. The
sole validation selection was positive in 56.9% of refits. Each
central 95% prediction range included zero. The audit therefore shows
sensitivity to the choice of training weeks, even on dates the
original fit selected. It does not revise eligibility or the forward
protocol. The reproducible audit is under
`data/v1-opening-structure-training-stability/`.
