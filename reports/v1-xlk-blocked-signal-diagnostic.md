# One-share diagnostic for blocked XLK signals

Register before computing. Use the six recorded positive XLK signals
rejected by the planned-loss budget in the examined September–
November 2026 window. Calculate the fixed one-share label under
the original resting cap, opening stop, expiry and costs. Require
complete available bars through the possible exit and retain any
nonfills. This describes the signals conditional on taking one
share. It does not change the risk limit or count as account-level
confirmation. No forward or holdout data.

## Results

All six one-share entries filled under the adverse bar proxy.
Five lost money and one gained $3.29. Their combined one-share
net was −$8.40. The available price path therefore supplies no
positive evidence for these six signals even without the size
rejection. The account replay still has zero fills and $0 net.
Reproduce with
`uv run --no-sync python data/v1-sector-later-replay/xlk_blocked_labels.py`.
