# Opening model with capped standardized features

Register before fitting. Hold eligibility, the original ten inputs,
training dates, penalty and stop-aware net labels fixed. Standardize
from training rows, then cap standardized inputs symmetrically at
three standard deviations. Center the capped design on its training
mean and fit the original ridge recipe. Apply the same transform to
evaluation. The three-standard-deviation cutoff is fixed and no grid
is run. Attempt only when predicted net is positive.

Require positive one-share net and a per-date advantage over always
attempt in both approved splits before portfolio replay. No later,
forward or holdout data.

## Results

At least one feature was capped in 25 of 495 training rows.
Exploration lost $0.09 on 11 one-share fills. Validation earned
$0.44 on the same April 2 trade as the original model. The
challenger failed the exploration gate and did not reach portfolio
replay. Reproduce with
`uv run --no-sync python data/v1-opening-capped-features/screen.py`.
