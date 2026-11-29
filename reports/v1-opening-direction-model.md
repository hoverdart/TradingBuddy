# Stop-aware opening-structure direction model

Register before fitting. Use the ten features and earlier training period
of the opening-structure model, with identical capped entries, stop-aware
executions and no-fill treatment. Change the training target from dollar
net to its sign: +1 for a winner, −1 for a loser and 0 for a flat or
unfilled outcome. This gives each observed winner or loser equal weight.
Use standardized ridge with penalty 10, the same unpenalized intercept,
and entry only if the fitted sign score is strictly positive.

Score the existing exploration and validation windows without refitting.
Report modeled dollars rather than sign scores as economic results.
Require positive net and better net per eligible date than always attempt
on both splits to advance to portfolio replay. This is a separate research
candidate and does not change the frozen prospective model. The examined
later window, the prospective window, and original holdout are outside scope.

## Results

The frozen fit used 495 earlier sessions. It scored the same 328
exploration and 82 validation dates as the dollar-target model. It
filled twice in exploration for +$0.99 and made no attempts in
validation. It failed the positive-net gate. The fit and prediction
trace are under `data/v1-opening-direction-model/`.
