# Opening model with ranked inputs

Register before fitting. Replace the ten raw opening inputs with their
midrank percentiles against the fixed 2022–2024 training rows. Map
values outside the training range to the appropriate boundary. Then
standardize and fit the existing ridge model with the same outcome,
penalty, costs and positive-score rule. This bounds the influence of
a very large feature observation without dropping sessions.

Require positive one-share net and an advantage over always attempt
per scored date in exploration and validation before portfolio replay.
No later, forward or holdout observations enter the experiment.

## Results

The model produced no positive scores on 328 exploration and 82
validation dates. The ranked transformation retained the original
eligible observations while yielding no trades. It failed the
positive-net gate and did not proceed to portfolio replay.
Reproduce with
`uv run --no-sync python data/v1-opening-rank-feature-model/screen.py`.
