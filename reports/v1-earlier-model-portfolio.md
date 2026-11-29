# Earlier-trained model portfolio gate

Register before portfolio replay. Reuse the frozen earlier-trained
coefficients and strictly positive predictions on the two existing research
splits. Run independent $1,000 accounts for the predicted-positive dates,
the always-attempt dates, and cash. Use the same opening-range stop
portfolio runner already exercised in stabilization research, including
the original cap, resting entry, sizing, protective stops, settlement,
scheduled exit, all account risk halts, and unchanged costs. Move only
the entry signal from the prior rule to the frozen model.

Require positive net, higher net per closed trade than the always-attempt
control, and no unresolved position or terminal halt on both research
splits. Report trade counts and halt dates so unequal exposure is visible.
A pass is a portfolio research gate. It does not provide confirmation
on fresh data or justify execution.

## Results

| Split | Arm | Closed trades | Sessions processed | Net | Terminal halt |
|---|---|---:|---:|---:|---|
| Exploration | Model | 19 | 334 | −$5.08 | None |
| Exploration | Always attempt | 50 | 53 | −$30.07 | Drawdown |
| Exploration | Cash | 0 | 334 | $0.00 | None |
| Validation | Model | 2 | 83 | +$2.61 | None |
| Validation | Always attempt | 55 | 57 | −$29.16 | Drawdown |
| Validation | Cash | 0 | 83 | $0.00 | None |

The model failed the exploration profitability requirement despite losing
less per trade than the always-attempt arm. The controls halted early and
the model traded far less often. The validation result rests on two
trades. No positions were unresolved. Prediction and runner hashes and
the reconciled account trace are in `data/v1-earlier-model-portfolio/`.
No reserved window was accessed.
