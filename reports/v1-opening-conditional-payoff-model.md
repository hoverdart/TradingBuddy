# Opening model with conditional win and loss sizes

Register before fitting. Keep the existing logistic win-probability
fit on filled 2022–2024 observations. Estimate one ridge regression
for the net of winning fills and another for the net of nonwinning
fills, using the same training-only feature scale and penalty 10.
Use unpenalized intercepts and constrain the winning prediction to
be nonnegative and the nonwinning prediction to be nonpositive.
Weight the estimated payoffs by the predicted win probability.

Attempt only when expected net is positive. Expiries count as zero
in evaluation. Require positive one-share net and a per-date lead
over always attempt in both approved splits before portfolio replay.
No later, forward or holdout data.

## Results

The model lost $0.13 on four exploration fills and gained $0.44
on the same April 2 validation fill as the original opening fit.
Estimating payoff sizes separately produced more signals than the
constant-payoff model, without clearing the exploration gate.
The challenger did not reach portfolio replay. Reproduce with
`uv run --no-sync python data/v1-opening-conditional-payoff-model/screen.py`.
