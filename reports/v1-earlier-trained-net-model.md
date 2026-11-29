# Earlier-trained frozen net model

Register before fitting. Use the same six features, standardization,
ridge penalty of 10, unpenalized intercept, and positive predicted-net
decision rule as the expanding walk-forward model. Fit once using eligible
sessions in the 501-session earlier window. Freeze the fitted means, scales,
intercept, and coefficients. Apply without refitting to the existing
exploration and validation periods. This tests whether a longer independent
training history helps. Both scoring splits have already informed research.

Regenerate earlier training outcomes from the same one-share resting entry
at 10:00, limit through 10:30, and scheduled exit ending 15:55. Use frozen
execution assumptions, fees, and zero for no fill. Require usable signal
inputs on both assets and the required outcome observations. Do not
interpolate missing bars. Require positive net and better net per eligible
date than the always-attempt control on both scoring splits before
portfolio testing. Report cash, scored counts, fill counts, model error,
fully recorded predictions and training date span. Reserved data remain
outside scope.

## Results

The fit used 495 eligible sessions from October 3, 2022 through
September 27, 2024. All predictions followed the final training date.

| Split | Scored | Model fills | Model net | Always-attempt net | Mean absolute error |
|---|---:|---:|---:|---:|---:|
| Exploration | 328 | 19 | +$1.79 | −$38.30 | $0.269 |
| Validation | 82 | 2 | +$0.69 | −$11.51 | $0.295 |

The frozen fit passed the preliminary gate, but validation contains only
two trades. The comparison is against an always-attempt control and does
not establish value at matched exposure. A complete simulation with
settlement, sizing and exits is the next gate before fresh confirmation.
The reproducible script, fit coefficients, snapshot hashes, and scored
dates are in `data/v1-earlier-trained-net-model/`.
