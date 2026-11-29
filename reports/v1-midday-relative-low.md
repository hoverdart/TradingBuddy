# Midday XLF support during an SPY breakdown

Register before replay. Compare the low from noon through 13:00 ET
with the low from the open through noon, using disjoint completed
minute bars. On eligible sessions where SPY's afternoon low is
strictly below its morning low, buy XLF if its corresponding low
holds at or above its morning low. The comparison buys when XLF
also breaks its low. Keep the prior Phase 2 midday screen's common
eligibility, 13:00 decision, one-share resting entry, exit and costs.
Require positive net and an advantage per fill without unresolved
exits in both splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 34 | −$4.84 | −$0.142 | −$0.088 |
| Validation | 8 | −$0.84 | −$0.106 | −$0.005 |

All filled positions had modeled exits. The candidate lost money
and underperformed the comparison in both splits. It stops at
the one-share screen. Reproduce with
`uv run --no-sync python data/v1-midday-relative-low/screen.py`.

## Fixed-fill attribution

Register before computing. For the same filled trades, measure
entry-minute close to 15:55 close. Reconcile the difference
between that move and modeled net to the entry premium, exit
drag and fees. Compare both cohorts in each split.

| Split | Candidate close move per fill | Comparison close move per fill |
|---|---:|---:|
| Exploration | −$0.027 | +$0.031 |
| Validation | +$0.033 | +$0.101 |

All 88 filled records reconciled to the saved nets. The candidate
lagged its comparison on price movement alone in both splits. In
validation, its larger average entry premium also widened the
realized gap. Reproduce with
`uv run --no-sync python data/v1-midday-relative-low/attribution.py`.
