# Local stop-aware XLF model

Register before fitting. Use the earlier-only training window, six
standardized features and stop-aware one-share execution labels from the
stop-aware ridge experiment. For each scored date, average the labels
of the nearest floor-square-root-of-training-count earlier observations
in standardized Euclidean distance. Break equal distances by training
date. The neighbor count formula is fixed here and is not tuned. Attempt
entry only for strictly positive predicted net. Freeze the fitted feature
scales and training examples for all scored dates.

Report positive-net gate and net per eligible date versus always attempt
on both research splits. Neither reserved window is in scope. This
tests a local relationship with no search over neighbor counts or model
thresholds.

## Results

The fixed formula produced 22 neighbors from 495 training dates.
It attempted and filled five exploration trades, netting +$0.13 across
328 scored dates. It attempted zero trades across 82 validation dates
and tied cash. The always-attempt controls finished at −$39.55 and
−$11.03 respectively. The candidate failed the positive-net gate.
Neighbor dates and predictions are saved under
`data/v1-local-stop-aware-model/`.
