# Opening model without overnight gaps

Register before fitting. Keep the original opening model's eligible
dates, stop-aware outcome labels, costs and ridge penalty. Remove the
overnight-gap input for both XLF and SPY, leaving eight features known
within the current session. Keep prior-close availability eligibility
for comparable samples. Fit once on 2022–2024 and attempt only for
positive predictions. Use no dividend feed or adjusted series.

Require positive one-share net and better net per scored date than
always attempt in both approved splits before portfolio replay.
Use no later, forward or original holdout data.

## Results

The no-gap model earned $0.33 on seven exploration fills in the
one-share replay. It did not attempt any entry on 82 validation
dates. That failed the positive-net validation gate, so the
challenger did not enter stateful replay. All scored dates matched
the original model. Reproduce with
`uv run --no-sync python data/v1-opening-no-gap-model/screen.py`.
