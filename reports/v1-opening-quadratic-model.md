# Quadratic opening model

Register before fitting. Use the ten original 10:00 opening inputs
from XLF and SPY. Standardize them using the 2022–2024 training rows.
Add their squares and each distinct pairwise product, and standardize
all resulting features on the same training rows. Fit one ridge model
using the existing penalty and stop-aware one-share target. Keep the
strictly positive score rule, costs and eligibility unchanged.

Require positive one-share net and better net per eligible date than
always-attempt in both exploration and validation before portfolio
replay. The later, forward and original holdout windows are excluded.

## Results

The model fit 65 features on 495 earlier rows. It filled 16 of 17
exploration attempts for −$2.84 and all six validation attempts for
+$0.34 under the one-share assumptions. It failed the positive-net
exploration gate. Portfolio replay was not run. The broader model
traded more frequently, but the added activity did not produce
positive net in both splits. Reproduce with
`uv run --no-sync python data/v1-opening-quadratic-model/screen.py`.
