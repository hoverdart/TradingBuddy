# XLF walk-forward net-return model

Register before fitting. Predict the one-share net outcome of attempting the
existing 10:00 resting entry and 15:55 exit, assigning zero to no fill.
Use six features available at 10:00: overnight gap, open-to-decision change,
and first-half-hour range divided by open, for XLF and SPY. Require complete,
positive-volume, on-time first-half-hour bars and the immediately preceding
completed session close for each instrument.

Fit ridge regression with an unpenalized intercept and penalty 10 in
standardized feature coordinates. Fit means and population scales on the
training history only. Use scale one for a constant feature. Start after
60 complete opportunities and refit on all strictly earlier observations
for each prediction. Use the same expanding process across the original
exploration/validation boundary. Attempt entry only if predicted net is
strictly positive. There is no parameter, symbol, date, or threshold search.
The later reserved data and original holdout are out of scope.

Compare with cash and the same capped entry attempted on every scored date.
Require positive net and a higher net per eligible date than the
unconditional control in each split. Report counts, trade outcomes,
absolute prediction error, and the full time-stamped prediction ledger.
This is research on previously examined periods. The screen omits
settlement, account sizing and protective exits.

## Results

| Split | Scored dates | Model fills | Model net | Always-attempt net | Mean absolute prediction error |
|---|---:|---:|---:|---:|---:|
| Exploration | 268 | 42 | −$6.63 | −$29.50 | $0.296 |
| Validation | 82 | 6 | +$0.79 | −$11.51 | $0.290 |

The model improved net per scored date versus the always-attempt control
but traded substantially less. Exploration remained negative, so it did
not pass. Every prediction records the last training date and size. The
runnable screen and predictions are under `data/v1-walk-forward-net-model/`.
