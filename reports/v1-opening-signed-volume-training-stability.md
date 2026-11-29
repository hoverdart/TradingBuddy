# Signed-volume training stability

Register before computing. Rebuild the registered 495-row training fit
and verify its coefficients and ten selected exploration and validation
scores. Resample whole ISO weeks 1,000 times with replacement, drawing
the original number of weeks with seed 20261128. Refine neither the
features nor the score threshold. Measure the share of positive refits
and the central 95% score range for each originally selected date.
These are conditional sensitivity measures. Use no later historical,
forward or holdout bars.

## Results

The rebuilt model reproduced all twelve coefficients and all ten
selected scores. Positive-score frequency across the nine exploration
dates ranged from 49.1% to 81.2%. The sole validation date scored
positive in 50.4% of the refits. All ten central 95% ranges crossed zero.
The two dates added by signed volume, which produced its exploration
gain, scored positive in 49.1% and 50.3% of refits. The forward
comparison retains the registered fit. Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-training-stability/audit.py`.
