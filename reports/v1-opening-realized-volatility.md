# Opening model with realized volatility

Register before fitting. Add one input per instrument to the original
ten-feature opening model. Calculate the square root of the sum of
squared log price changes over the first 30 completed minutes, using
the session open as the starting price and each minute close after
that. Keep the registered availability checks. This distinguishes a
volatile path from a steady move through the same high–low range.

Fit the same stop-aware ridge recipe on 2022–2024 training rows and
retain the positive-score rule. Require positive one-share net and
advantage over always-attempt per scored date in both exploration and
validation before portfolio replay. No later, forward or holdout data.

## Results

The fit used 495 training rows. The challenger lost $0.30 on seven
exploration trades and gained $0.44 on the same sole validation trade
as the original fit under one-share execution assumptions. It failed
the positive-net exploration requirement, so portfolio replay was
skipped. Reproduce with
`uv run --no-sync python data/v1-opening-realized-volatility/screen.py`.
