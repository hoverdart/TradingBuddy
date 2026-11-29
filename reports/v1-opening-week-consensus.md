# Opening signals robust to omitting any training week

Register before fitting. Train the original ten-feature ridge recipe on
all earlier rows and on each leave-one-ISO-week-out subset. Require
the full fit and every leave-one-week-out fit to predict strictly
positive net before attempting a trade. This is a fixed unanimity
rule, with no rule or parameter selected from scored outcomes.

Evaluate the same dates and one-share costs in both approved splits.
Require positive net and a per-date advantage over always attempt in
both for portfolio replay. No forward, later or holdout data.

## Results

The local research matrix reproduced the frozen fit, scores, fills
and labels exactly before the experiment. It contains 495 training,
328 exploration and 82 validation rows with source checksums under
`data/v1-opening-research-matrix/`.

The model used 104 leave-one-week-out fits. Three original
exploration entries remained positive across every fit and earned
$0.74 one-share net. The sole original validation trade failed the
unanimity rule, leaving zero validation entries. The challenger
did not advance. Reproduce the screen with
`uv run --no-sync python data/v1-opening-week-consensus/screen.py`.
