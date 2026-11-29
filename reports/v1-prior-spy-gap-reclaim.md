# XLF after SPY retraces a prior down gap

Register before computing. On the existing XLF 10:00 opportunity
set, test dates immediately after a session where SPY opened below
its prior close and ended above that same close. Compare against
dates after a down-gap session that did not reclaim the previous
close. This tests whether a completed broad-market reversal carries
into the next session.

Require adjacent sessions and timely, positive-volume SPY bars
at the regular open and close. Reuse the fixed Phase 2 XLF resting
entry, 15:55 exit and costs. Require positive net and better net
per fill than the comparison in both examined splits.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 40 | −$4.84 | −$0.121 | −$0.144 |
| Validation | 16 | −$1.40 | −$0.088 | −$0.032 |

The rule lost money in both splits and underperformed its comparison
in validation. It failed the advancement requirement. Reproduce with
`uv run --no-sync python data/v1-prior-spy-gap-reclaim/screen.py`.
