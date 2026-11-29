# Opening win-probability and payoff model

Register before fitting. On 2022–2024 filled trades, standardize the
original ten opening inputs and fit a ridge logistic model for
strictly positive one-share net. Use penalty 10 and an unpenalized
intercept. Estimate the mean winning and nonwinning payoffs from
those same training rows. Calculate expected net from the predicted
win probability and the two means. Enter only if expected net is
strictly positive. Expired attempts are zero in evaluation.

Require positive one-share net and an advantage over always attempt
per scored date in both approved splits before portfolio replay.
No later, forward or holdout data.

## Results

The break-even win probability implied by 468 filled training
rows was 52.36%. The strategy selected two exploration fills
for +$0.99 and no validation attempts. The exploration selections
exactly matched the earlier downside-weighted model. The fit failed
the positive-net validation gate and did not enter portfolio replay.
Reproduce with
`uv run --no-sync python data/v1-opening-win-payoff-model/screen.py`.
