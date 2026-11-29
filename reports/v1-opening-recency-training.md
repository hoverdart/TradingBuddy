# Opening-structure model with recency-weighted training

Register before fitting. Retain both 2020–2024 training periods, the ten
features, and stop-aware outcomes of the pooled fit. Standardize and fit
ridge with observation weights decaying by half every 252 eligible
training sessions. Normalize the weights to mean one so the existing
ridge penalty of 10 stays on the same scale. Fit an unpenalized weighted
intercept. Keep the positive prediction threshold unchanged.

Score exploration and validation without refitting. Require positive net
and better net per eligible date than always attempt on both splits.
This is a fixed annual-timescale adaptation test. It does not replace
the registered prospective fit or access the reserved or later windows.

## Results

The weighted fit used 994 sessions, scored 328 exploration and 82
validation dates, and produced no positive predictions on either
split. Both net totals were $0.00, so the positive-net gate failed.
Recency weighting did not restore the entry behavior of the separately
frozen 2022–2024 fit. Fit coefficients and scores are under
`data/v1-opening-recency-training/`.
