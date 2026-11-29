# Bounded opening-structure model

Register before fitting. Reuse the earlier-only ten-feature model and
its stop-aware outcomes. After calculating training means and standard
deviations, clip standardized inputs at −3 and +3 both during fitting
and scoring. Use the conventional three-standard-deviation reference
from the prior feature audit, without comparing multiple bounds. Fit
the same penalty-10 ridge, allowing an unpenalized intercept by
centering the clipped columns using training data. Keep the decision
threshold at strictly positive predicted net.

Score the existing exploration and validation windows. Require positive
net and higher net per scored date than always attempt in both before
portfolio replay. No later historical, forward, or holdout data enter
this test. The frozen prospective model is unchanged.

## Results

The bounded fit used 495 earlier observations. It filled 11 exploration
trades for −$0.09 and one validation trade for +$0.44 after modeled
costs, over 328 and 82 scored dates. Exploration did not meet the
positive-net gate, so this variant does not advance. The fit and date
trace are under `data/v1-bounded-opening-model/`.
