# Stabilization portfolio with an opening-range stop

Register this separate portfolio variant before replay. Keep the gap-down
and SPY stabilization rule, paired control, cap, resting execution, costs,
account-level risk, and confirmation gate from the stabilization portfolio.
Replace its fixed percentage protective stop with the low of the first 30
XLF minutes, known at the 10:00 decision. Require all 30 minutes to be
visible and positive volume. Compute whole-share size from the new stop
distance and the same settled cash and 0.20% planned-loss budget.
Do not place an intent where the stop is at or above the cap.

This uses market structure and carries a different risk distance and
position size on each date. It is a post-observation research variant.
The same candidate and control dates are offered to the runner. Reserved
windows stay outside this run. A candidate needs positive net, higher net
per closed trade than the control, and no terminal halt or unresolved
position on both splits to advance.

## Results

| Split | Candidate net | Candidate trades | Control net | Control trades |
|---|---:|---:|---:|---:|
| Exploration | −$7.37 | 21 | −$9.13 | 16 |
| Validation | +$7.86 | 7 | −$1.83 | 8 |

The variant beat its matched control per trade on both splits. Its
exploration net improved relative to the fixed-stop portfolio (−$15.84),
but remained negative. Validation net was slightly lower than the prior
+$8.80. All accounts reconciled and all positions closed without terminal
risk halts. The registered gate still fails. Results and per-trade stop
and cap values are under `data/v1-stabilization-opening-range-stop/`.
