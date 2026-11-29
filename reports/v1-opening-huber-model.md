# Robust opening-outcome model

Register before fitting. Keep the original ten features, 2022–2024
training rows, stop-aware dollar labels and ridge penalty. Replace
squared residual loss with Huber loss. Set the transition once at
1.345 times the training-only normal-consistent median absolute
deviation of the original ridge residuals. Fit via iteratively
reweighted ridge with an unpenalized intercept and no validation
feedback. Attempt only for positive predictions.

Require positive one-share net and advantages over always attempt per
scored date in exploration and validation before portfolio replay.
No later, forward or holdout observations enter this test.

## Results

The fixed training cutoff was $0.187 per share and the fit converged in
21 iterations. It attempted no trades on the 328 exploration and 82
validation dates. The model finished flat on both splits, failing the
positive-net gate. Reducing the influence of extreme training residuals
removed the trade signals in this run. Reproduce with
`uv run --no-sync python data/v1-opening-huber-model/screen.py`.
