# Frozen opening-structure one-minute latency stress

Register a one-minute additional execution delay before running this
descriptive check. Keep the already examined model dates and 10:00
decision. Begin the resting order on the bar ending 10:03 instead of
10:02 and keep the original 10:30 expiry. A triggered sell executes on
the bar ending three minutes after the exit decision instead of two.
Queue the clock-based flatten at 15:52 so the scheduled fill still ends
at 15:55. Risk and stop decisions continue to use visible completed bars.
All bars between sell intent and execution must remain usable. Keep the
frozen 5 bps cost scenario, cap, sizing, and settlement. Compare against
the exact original replay on the same signal dates. This does not change
the forward protocol and uses neither forward data nor the original
holdout.

## Results

| Window | Closed trades in each run | Original net | One-minute delay net |
|---|---:|---:|---:|
| Exploration | 8 | +$0.12 | +$0.36 |
| Validation | 1 | +$1.82 | +$1.82 |
| Later historical | 6 | +$5.18 | +$5.45 |

The original result reconciled exactly in all three windows. None of the
delayed accounts halted or left an unresolved position. The delayed
scenario did not reduce net on these historical trades. This is a
small, fixed historical sensitivity and provides no basis for choosing
a production delay. The scripts and traces are under
`data/v1-opening-structure-latency-stress/`.
