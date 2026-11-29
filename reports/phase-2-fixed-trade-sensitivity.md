# XLF fixed-trade execution sensitivity

## Registered method

Reprice every filled primary H1 and H2 strategy trade and its paired random
control from the frozen v0.1.0 exploration and validation traces. Keep each
arm's realized trade set, order sides, sizes, execution minutes, exit reasons,
and halt point fixed. The comparison uses 5 bps additional slippage per side
and the same exploration-derived spread.

Use the open of the same designated execution minute as the alternative
reference price for both sides. Increase the buy price and decrease the sale
price by the same modeled half-spread and slippage fractions. Recompute actual
sell-side regulatory fees at the alternative price. Keep the timestamp when
the original completed-bar fill became visible. Report alternative prices
above the original buy cap as diagnostics and retain those trades in the fixed
sample.

Report full-arm and common-window totals, fill-price changes, and cap breaches.
The open is a historical reference price and does not establish an executable
quote. This sensitivity is conditional on the original fills and does not
rerun sizing, the entry cap, cash, or risk halts. Holdout is outside scope.

## Results

Net changes include modeled spread, slippage, and regulatory fees. All
464 previously filled round trips reconciled to the original replay.

| Split | Arm | Round trips | Frozen fills | Open reference | Difference |
|---|---|---:|---:|---:|---:|
| Exploration | H1 | 62 | −$30.27 | −$23.02 | +$7.25 |
| Exploration | H1 random | 64 | −$30.31 | −$24.10 | +$6.21 |
| Exploration | H2 | 58 | −$30.08 | −$23.74 | +$6.34 |
| Exploration | H2 random | 67 | −$30.31 | −$23.43 | +$6.88 |
| Validation | H1 | 52 | −$25.15 | −$17.76 | +$7.39 |
| Validation | H1 random | 64 | −$30.20 | −$20.83 | +$9.37 |
| Validation | H2 | 40 | −$21.25 | −$16.57 | +$4.68 |
| Validation | H2 random | 57 | −$30.45 | −$22.38 | +$8.07 |

| Shared window | Strategy open reference | Random open reference |
|---|---:|---:|
| Exploration H1, 27 sessions | −$13.77 | −$23.33 |
| Exploration H2, 26 sessions | −$8.68 | −$21.58 |
| Validation H1, 31 sessions | −$4.16 | −$20.43 |
| Validation H2, 34 sessions | −$5.10 | −$21.23 |

All repriced buys stayed within their original caps. Both strategies and
both random controls still lost money on both splits. The common-window
strategy losses were smaller than random, with fewer trades and less time
invested. The test leaves the original cap rejects, account paths, and halt
points fixed. Detailed per-trade reconciliation is saved locally in
`data/replay-fill-sensitivity-v1/sensitivity.json`.
