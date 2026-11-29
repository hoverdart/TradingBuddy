# Stop-aware afternoon XLF model

Register before fitting. Adapt the earlier-only ten-feature ridge model to
13:00 ET. Use the XLF and SPY overnight gaps and each instrument's
open-to-13:00 change, range, VWAP distance, and closing position within
that range. All data must be known at the decision. Use the same standardization method with scales
fitted on earlier data, ridge penalty of 10 and positive predicted net
gate, with no optimization of the time or threshold.

Train on one-share stop-aware outcomes using the 13:00 cap, trade-through
bars ending 13:02–13:30, and a protective stop at the lowest low in the
30 minutes ending at 13:00. The adverse sell occurs two minutes after
a qualifying completed close; otherwise flatten at 15:55. Preserve fees,
spread, 5 bps slippage, and zero for no fill. Require complete in-session
observations through the scheduled end. Score the existing exploration
and validation without refitting. Advance only if positive net and
better net per eligible date than always attempt on both splits.
No later, prospective, or original holdout data are in scope.

## Results

| Split | Scored dates | Model fills | Model net | Always-attempt net |
|---|---:|---:|---:|---:|
| Exploration | 328 | 1 | −$0.40 | −$35.03 |
| Validation | 82 | 1 | −$0.24 | −$8.41 |

The fit used 495 earlier opportunities. The afternoon model was still
sparse and neither trade was profitable after modeled costs. It failed
the screen. The code, fit, predictions and outcome trace are under
`data/v1-afternoon-structure-model/`.
