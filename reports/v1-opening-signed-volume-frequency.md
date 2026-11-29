# Signed-volume matched-frequency diagnostic

Register before computing. On the examined later historical window,
use exactly the challenger's number of attempts per ISO week. Enumerate
all same-week allocations if at most 10,000. Otherwise use 1,000
uniform draws, seed 20261128. Replay each in its own $1,000 portfolio
with the same cap, 5 bps costs, protective stop, and risk rules.
Reconcile the challenger, and report the median and central 95% net
range of matched schedules, plus the fraction at or above the
challenger. The weekly counts are known retrospectively. This tests
date selection conditional on activity within an examined window.
No forward or original holdout data enter the audit.

## Results

All 750 matching schedules resolved. The challenger earned +$5.18 on
six trades. The control median was +$1.51, also on six trades, with a
central 95% range from −$4.37 to +$8.19. Ninety-eight schedules (13.1%)
matched or beat the challenger. This puts the candidate above the
matched median while leaving the result within the range commonly
observed under the retrospective control. Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-frequency/audit.py`.
