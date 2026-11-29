# Pre-2020 chronological replication data

Use the four calendar years immediately preceding the earliest existing
training window. The first two are for training, September 30, 2016
through September 29, 2018. The next two are for evaluation, September
30, 2018 through September 29, 2020. The dates are selected by calendar
adjacency. Exchange sessions define the actual request boundaries.

Collect raw SIP minute bars for XLF and SPY into a separate quarantine.
Check dates, coverage and missing minutes only in this step. Leave gaps
unfilled. This collection excludes the original holdout and scheduled
forward window. Freeze the replication before reading evaluation
outcomes.

## Verified coverage

| Window | Sessions | Expected minutes per symbol | XLF observed | SPY observed |
|---|---:|---:|---:|---:|
| 2016–2018 training | 503 | 195,450 | 195,450 | 195,450 |
| 2018–2020 evaluation | 503 | 195,270 | 195,213 | 195,214 |

The archived raw SIP snapshots verified. Both training series are
complete on the exchange calendar. The evaluation gaps remain
unfilled, with exact session dates recorded in the reservation under
`data/quarantine/pre2020-chronological/`. No strategy outcomes were
computed in this coverage check.
