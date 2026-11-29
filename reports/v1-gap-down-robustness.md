# Gap-down resting-entry robustness audit

The original resting-entry screen remains failed. Before running this
diagnostic, register the following checks on its existing per-day output:
remove each ISO week in turn, report the fraction of leave-one-week-out
candidate totals that stay positive, and print the contribution of the
largest winning and losing sessions. For a descriptive uncertainty estimate,
resample complete ISO weeks with replacement within each split 10,000
times using seed 20261128. Report percentile intervals for net per eligible
candidate day and the candidate-minus-control difference per fill. Keep
weeks paired across candidate and control. No new strategy or threshold is
selected by these checks. Bootstrap intervals are descriptive diagnostics on
previously examined data.

| Diagnostic | Exploration | Validation |
|---|---:|---:|
| Weeks containing a signal | 25 | 11 |
| Positive after removing one week | 3 / 70 | 17 / 17 |
| 95% percentile interval, net per signal day | −$0.223 to +$0.249 | −$0.010 to +$0.301 |
| 95% percentile interval, advantage over control per fill | −$0.106 to +$0.398 | +$0.171 to +$0.614 |
| Largest gain on one signal day | +$3.29 | +$0.78 |
| Largest loss on one signal day | −$1.87 | −$0.56 |

Validation's positive total survived the removal of any single week, and
its relative per-fill advantage was positive throughout the reported
interval. The absolute net interval still included zero on both splits.
The original exploration failure stands. No additional market bars or
holdout data were read. The script and JSON results are under
`data/v1-gap-down-robustness/`.
