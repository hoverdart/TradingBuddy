# Signed-volume model with pooled historical training

Register before fitting. Train the twelve-feature signed-volume recipe
once on the existing consecutive 2020–2022 and 2022–2024 training
windows. Build the windows independently and combine eligible rows
with equal weight. Keep the original labels, ridge penalty, execution
assumptions and positive score gate. Freeze the fit before scoring
exploration and validation. Require positive realized one-share net
and a per-date advantage over always-attempt on both to advance to
portfolio replay. Later historical, forward and holdout data are
outside scope.

## Results

The pooled fit used 994 rows, with 499 from the first window and 495
from the second. It produced zero positive scores over 328 exploration
and 82 validation dates, so the portfolio gate was not reached.
Pooling both training windows removed the trade signals seen in the
recent-only signed-volume fit. Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-pooled/screen.py`.
