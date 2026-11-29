# XLF recovery into the final hour

Register before replay. On full sessions, test buying at 15:00 ET
when XLF is below its opening price but above its 14:30 close.
Compare against the remaining below-open sessions. Require both
signal bars and the opening bar to be complete and available.
Use the existing one-share resting cap and trade-through rule
during 15:02–15:30, with the original 15:55 adverse exit, spread,
slippage and fees. Require positive net, higher net per fill than
the comparison and no unresolved exits in both examined Phase 2
splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 80 | −$12.25 | −$0.153 | −$0.123 |
| Validation | 20 | −$2.57 | −$0.128 | −$0.125 |

No exit was unresolved. The candidate lost money in both splits
and underperformed the comparison per fill. Reproduce with
`uv run --no-sync python data/v1-late-session-recovery/screen.py`.

## Fixed-fill attribution

Register before computing. Use the same fills and measure each move
from the entry-minute close to the 15:55 close. Reconcile the gap
between that price benchmark and modeled net using the entry
premium, exit drag, and fees.

The candidate's close-to-close move averaged −$0.032 in exploration
and −$0.019 in validation. The comparison averaged −$0.004 and
−$0.010, respectively. All 182 filled rows reconciled exactly to
saved trade net. The directional result was negative even before
the modeled entry and exit differences and fees. Reproduce with
`uv run --no-sync python data/v1-late-session-recovery/attribution.py`.

## SPY-led late-session recovery

Register before computing. Keep the original late-session XLF
opportunity set and executions. Replace the XLF 14:30–15:00
recovery condition with a strictly positive SPY move over those two
closes. The comparison uses other eligible dates. Require both SPY
bars to be causally available and have positive volume. Apply the
original positive-net and better-net-per-fill requirements in both
splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 79 | −$10.97 | −$0.139 | −$0.142 |
| Validation | 13 | −$1.89 | −$0.145 | −$0.118 |

Every original opportunity had both SPY bars. The SPY condition
shared 66 of its 83 exploration signals and 11 of its 14 validation
signals with the XLF condition. It lost money in both splits and
underperformed per fill in validation, failing the screen.

Reproduce with
`uv run --no-sync python data/v1-late-session-recovery/spy_lead.py`.
