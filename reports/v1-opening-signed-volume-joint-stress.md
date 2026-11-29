# Signed-volume joint execution stress

Register before replay. Combine the existing 10 bps per-side slippage
assumption with two extra minutes of execution delay. Keep the same
signed-volume decisions, spread, stop, expiry, sizing, fees and
settlement. Replay exploration, validation and the examined later
window. Require positive net and no terminal halt in all three for the
candidate to have survived this particular stress. Reconcile the
original 5 bps, zero-extra-delay baseline. The frozen forward
evaluation and original holdout are outside this experiment.

## Results

| Window | Baseline net (closed trades) | Joint stress net (closed trades) |
|---|---:|---:|
| Exploration | +$4.86 (9) | +$2.19 (8) |
| Validation | +$1.82 (1) | +$1.72 (1) |
| Examined later | +$5.18 (6) | +$4.59 (6) |

The baseline reproduced the original traces' net and trade counts.
All stressed accounts finished without terminal halts or unresolved
positions. An exploration attempt went unfilled. The challenger
survived the stated joint stress on the examined data. The validation
result still rests on one trade. Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-joint-stress/stress.py`.
