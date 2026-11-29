# Frozen opening-structure cost stress

Register before calculating this grid. Use the preregistered v0 additional
slippage grid of 0, 2, 5 and 10 bps per side. Hold fixed the opening-structure
model's predictions and decision dates in exploration, validation, and the
now-examined later historical window. Apply each slippage rate to resting
entry trade-through and adverse sell prices, with unchanged spread, price cap,
fees, stop, account sizing and settlement. Run each arm independently at
$1,000 starting cash. Higher slippage can change which decisions fill, so
report attempts, fills and terminal status along with the dollar result.

This describes execution sensitivity after historical outcomes were examined.
The forward test keeps 5 bps, and neither the forward observations nor the
original holdout are used.

## Results

Each cell is net after modeled trading costs and closed trades in
parentheses. The 5 bps baseline exactly reproduced the original traces.

| Split | 0 bps | 2 bps | 5 bps | 10 bps |
|---|---:|---:|---:|---:|
| Exploration | +$0.84 (8) | +$0.55 (8) | +$0.12 (8) | −$2.39 (7) |
| Validation | +$1.92 (1) | +$1.88 (1) | +$1.82 (1) | +$1.72 (1) |
| Later historical | +$7.83 (7) | +$5.63 (6) | +$5.18 (6) | +$4.43 (6) |

The later-window result stayed positive across the grid. Exploration
turned negative at 10 bps, when one entry failed to fill. Validation
still represents one trade. All accounts closed positions and avoided
terminal halts. The detailed traces are under
`data/v1-opening-structure-cost-stress/`.
