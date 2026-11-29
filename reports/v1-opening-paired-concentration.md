# Shared outcomes across the two XLF opening models

Use only existing Phase 2 traces from exploration, validation and the
examined later window. Reconcile each account, match closed positions
by session date, and compare realized net on matching dates. For an
equal-weight research comparison, average the two account nets by
session, counting no trade as zero. Report the largest session's
contribution and the remaining sum. This measures common exposure
between the two separately sized simulations.

| Window | Shared closes | Combined only | Signed volume only | Equal-weight net | Net excluding strongest session |
|---|---:|---:|---:|---:|---:|
| Exploration | 7 | 1 | 2 | +$2.49 | +$0.61 |
| Validation | 1 | 0 | 0 | +$1.82 | Unavailable |
| Later historical | 6 | 0 | 0 | +$5.18 | +$0.27 |

Realized net matched exactly on all 14 shared dates. The two models
added three distinct positions in exploration and shared every closed
position in validation and in the later window. November 4 contributed
$4.90 of the $5.18 later net. In the forward test, count shared
positions once when describing independent trade evidence and retain
both candidates' registered gate results.

Reproduce with
`uv run --no-sync python data/v1-opening-paired-concentration/audit.py`.
