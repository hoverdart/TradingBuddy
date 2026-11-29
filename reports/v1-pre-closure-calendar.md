# XLF before an exchange closure

Register before grouping. Test whether long intraday XLF trades do
better on sessions immediately preceding at least two non-session
calendar days, including ordinary weekends. The comparison enters on
other eligible sessions. Determine the next session from the exchange
calendar, including beyond the split boundary. The calendar flag is
available before the decision.

Reuse the examined Phase 2 one-share resting entry at 10:00 ET and
scheduled exit at 15:55 ET, with inherited execution assumptions, costs,
and data eligibility. Require a positive net and greater net per fill
than the comparison in both splits before running a portfolio replay.
Use the saved screen traces only.

| Split | Pre-closure fills | Pre-closure net | Pre-closure net per fill | Ordinary net per fill |
|---|---:|---:|---:|---:|
| Exploration | 63 | −$8.30 | −$0.132 | −$0.119 |
| Validation | 16 | −$2.35 | −$0.147 | −$0.141 |

Both cohorts reconcile to the source totals in each split. The rule
failed both criteria in both splits, so it stops at the one-share
screen.

Reproduce with
`uv run --no-sync python data/v1-pre-closure-calendar/screen.py`.
