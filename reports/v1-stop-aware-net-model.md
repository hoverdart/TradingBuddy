# Earlier-trained stop-aware XLF model

Register before fitting. Keep the six earlier-trained model features,
training dates, ridge penalty, standardization, and positive predicted-net
entry decision. Replace the label with net one-share results that include
the portfolio's opening-range stop. Start monitoring after entry is visible.
If a completed close reaches the stop, use the adverse sell on the bar
ending two minutes later. Otherwise use the scheduled exit ending 15:55.
Require complete, on-time, positive-volume observations through the scheduled exit, including dates that exit early.
Use the original cap, costs, resting entry, and zero for expiry.

Train once on earlier data and compare scored research dates with the
always-attempt control at the same execution rules. Require positive net
and better net per eligible date on both splits to advance. These labels
capture the protective price stop. Portfolio halts and sizing are a
subsequent gate. No reserved data will be used.

## Results

The fit used 495 earlier opportunities, ending September 27, 2024.

| Split | Scored dates | Model fills | Model net | Always-attempt net | Mean absolute error |
|---|---:|---:|---:|---:|---:|
| Exploration | 328 | 6 | +$0.08 | −$39.55 | $0.188 |
| Validation | 82 | 0 | $0.00 | −$11.03 | $0.239 |

A stop-aware label made the decision rule more selective. It attempted no
entries in validation and tied cash there. The model fails the positive-net
gate. Its error describes a different outcome from the scheduled-exit
model and is not a head-to-head measure of forecast quality. The fit and
prediction trace are under `data/v1-stop-aware-net-model/`.
