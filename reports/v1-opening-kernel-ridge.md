# Opening kernel ridge model

Register before fitting. Use the verified ten-feature research matrix.
Fit a radial-basis kernel ridge model on 2022–2024 only. Standardize
with training statistics. Set the squared bandwidth to the median
strictly positive pairwise squared distance in standardized training
space. Center the kernel using training means and keep the original
ridge penalty of 10 and the unpenalized outcome intercept. Attempt
only on a strictly positive score. There is no parameter sweep.

Require positive one-share net and a per-date advantage over always
attempt in both approved splits before portfolio replay. Use no later,
forward or holdout data.

## Results

The 495-row fit selected two exploration trades for a combined
one-share loss of $0.18 and no validation trades. It failed both
positive-net gates. The nonlinear similarity model did not resolve
the activity or profitability problem. Reproduce with
`uv run --no-sync python data/v1-opening-kernel-ridge/screen.py`.
