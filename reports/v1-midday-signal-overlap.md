# Midday XLF signal overlap

Compare the four saved Phase 2 rules that share 13:00 resting
execution and the SPY-nonpositive eligibility filter. Match candidate
fills by date. Reconcile exact net when multiple rules use the
same simulated trade. Report how many distinct dates were filled,
how many were winners, and per-rule fill and net counts. Counting
each date once describes common exposure and does not simulate an
additional strategy.

| Split | Fills summed across rules | Unique fills | Unique winners | Net counting each date once |
|---|---:|---:|---:|---:|
| Exploration | 175 | 108 | 27 | −$15.70 |
| Validation | 40 | 24 | 6 | −$2.63 |

Identical timestamps and net amounts reconciled on all overlapping
dates. All five relative-VWAP validation fills were also sector
leadership fills. After removing duplicate observations, one in four
trades won in each window and the totals remained negative.
Reproduce with
`uv run --no-sync python data/v1-midday-signal-overlap/audit.py`.

## Common eligible comparison

Register before computing. Use all filled trades from the common
midday sector-leadership screen, counting each once. Compare those
selected by at least one of the four rules with the remaining fills.
Report win counts and per-fill net. The combined cohort is a
retrospective diagnostic on examined dates.

| Split | Selected fills | Selected net per fill | Remaining fills | Remaining net per fill |
|---|---:|---:|---:|---:|
| Exploration | 108 | −$0.145 | 43 | −$0.085 |
| Validation | 24 | −$0.110 | 13 | −$0.088 |

The two cohorts reconcile to all 188 fills in the common screen.
The combined selection underperformed the remaining fills in both
splits. The four rules provide no case for promoting this version
of the midday setup to a forward test.
