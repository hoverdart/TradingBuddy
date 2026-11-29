# Opening-structure trade concentration audit

Use the frozen primary account traces from exploration, validation, and
the examined later window. Reconcile trade net to ending account value.
Report wins, losses, median trade, largest gain, largest loss, and
leave-one-trade-out results. Removing an outcome here is arithmetic on
the frozen trace. It does not recreate sizing or risk state and isolates
contribution only. A window with one trade has no leave-one-out estimate.
No strategy choices or forward rules change, and no bars are accessed.

## Results

| Window | Wins / losses | Median trade | Largest winner | Net without largest winner |
|---|---:|---:|---:|---:|
| Exploration | 4 / 4 | −$0.21 | +$1.88 | −$1.76 |
| Validation | 1 / 0 | +$1.82 | +$1.82 | unavailable |
| Later historical | 2 / 4 | −$0.44 | +$4.90 | +$0.27 |

Only four of eight exploration leave-one-out totals remained positive.
All six later leave-one-out totals remained positive, but removing the
best trade left just $0.27. It contributed about 95% of the later net.
The analysis reconciled all 15 closed trades and used only stored
traces. Code and results are under
`data/v1-opening-structure-concentration/`.
