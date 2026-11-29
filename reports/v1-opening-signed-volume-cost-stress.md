# Signed-volume execution cost sensitivity

Register before replay. Keep signed-volume decisions fixed in exploration,
validation and the examined later historical window. Apply the existing
0, 2, 5 and 10 bps per-side slippage grid using the same spread, cap,
resting entry, protective stop, fees, sizing and settlement. Reconcile
5 bps to the original challenger traces. Report realized trade count,
net and terminal halt status. This is historical sensitivity analysis.
The forward protocol and original holdout are outside the experiment.

## Results

Net includes modeled costs. Closed trade counts are in parentheses.

| Window | 0 bps | 2 bps | 5 bps | 10 bps |
|---|---:|---:|---:|---:|
| Exploration | +$5.81 (9) | +$5.43 (9) | +$4.86 (9) | +$2.13 (8) |
| Validation | +$1.92 (1) | +$1.88 (1) | +$1.82 (1) | +$1.72 (1) |
| Examined later | +$5.92 (6) | +$5.63 (6) | +$5.18 (6) | +$4.43 (6) |

The challenger remained positive across the grid and avoided terminal
halts in all 12 runs. At 10 bps exploration one entry stopped filling.
The primary model posted −$2.39 in the same exploration scenario. The
two models still share validation's sole trade and the later window's
six trades at 5 and 10 bps. This stress test demonstrates sensitivity
within the existing fill model and uses the same examined periods.
Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-cost-stress/stress.py`.
