# XLF relative overnight gap recovery

Register before computing cohort results. Within the previously registered
XLF gap-down cohort (gap at most −0.50%), compare the XLF and SPY raw
overnight gaps on the same sessions. The candidate trades only when XLF's
gap is strictly below SPY's. The control trades the remaining gap-down
dates. Both gaps use the previous exchange session close and the first
completed regular minute's open, visible before the 10:00 decision.

Reuse the frozen one-share resting-entry and exit results. Entry cap,
observation window, spread, slippage, fees, and no-fill treatment remain
identical. Require positive net and higher net per fill than the control
on both splits. This is exploratory, conditional on previously examined
outcomes. Report the cohort counts and retain missing context as an
explicit exclusion. Reserved windows are outside scope.

## Results

| Split | Relative-weakness fills | Net | Net per fill | Control fills | Control net per fill |
|---|---:|---:|---:|---:|---:|
| Exploration | 23 / 23 | −$1.43 | −$0.0623 | 14 / 16 | +$0.0444 |
| Validation | 14 / 15 | +$2.04 | +$0.1456 | 1 / 1 | +$0.4404 |

No XLF gap-down session lacked SPY context. Filtering to relative weakness
did not satisfy the gate and did not solve the exploration loss. The
validation control has one observation, which is too little to estimate
a reliable difference. Per-date records and the reproducible script are
under `data/v1-relative-gap-recovery/`. Reserved windows were untouched.
