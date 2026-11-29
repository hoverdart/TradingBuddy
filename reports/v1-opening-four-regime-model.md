# Four-regime opening model

Register before fitting. Split the earlier training sessions into four
groups by the signs of the XLF overnight gap and the SPY open-to-10:00
move. Treat zero as nonpositive. Estimate one net outcome per group
using its training average shrunk toward the overall training mean
with ten pseudo-observations. The group forecast must be strictly
positive to attempt. This tests broad directional regimes without
optimizing the partitions or thresholds.

Require positive one-share net and better net per date than always
attempt in both approved splits before portfolio replay. Use the
original matrix eligibility and outcomes. No later, forward or
holdout data.

## Results

Each of the four groups had 113–135 training observations.
Their estimates ranged from −$0.115 to −$0.074 per share.
The model attempted zero trades on 328 exploration and 82
validation dates. No broad direction group supported a positive
entry forecast under the original fill and cost assumptions.
Reproduce with
`uv run --no-sync python data/v1-opening-four-regime-model/screen.py`.
