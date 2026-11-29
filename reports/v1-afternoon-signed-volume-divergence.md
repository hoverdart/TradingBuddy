# XLF afternoon price and signed-volume divergence

Test whether XLF recovers after falling from 13:30 to 14:00 ET while
the up-close minutes carry more total volume than the down-close
minutes. Compare with other sessions that fell over the same
half hour. Weight each minute's close-to-close direction by its
volume, counting unchanged closes as zero. This is a bar-volume
proxy and does not classify trades by aggressor.

At 14:00 require the 13:30 reference close and all 30 subsequent
bars to be visible. Use one share, the original limit cap, a
trade-through fill during 14:02–14:30, a 15:55 adverse exit, and
the existing costs. Require positive net, better net per fill
than the control, and zero unresolved exits in both reviewed
windows before considering a forward run.

| Window | Signals | Fills | Candidate net | Candidate net per fill | Control net per fill |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 43 | 41 | −$5.21 | −$0.1270 | −$0.0924 |
| Validation | 11 | 11 | −$0.27 | −$0.0249 | −$0.0840 |

No exit was unresolved. The filter reduced the validation loss per
fill but worsened exploration. It lost money after costs in both
windows and failed the promotion gate.

Reproduce with `uv run python data/v1-afternoon-signed-volume-divergence/screen.py`.

## Price attribution

On the same simulated fills, compare the 14:00 decision close and
15:55 exit close. Report mean dollars per share and the adjustment
from the close-to-close move to modeled net. Keep the fills fixed.

| Window | Cohort | Gross per fill | Execution adjustment per fill | Net per fill |
| --- | --- | ---: | ---: | ---: |
| Exploration | Positive signed volume | −$0.01695 | −$0.11005 | −$0.12700 |
| Exploration | Control | +$0.01905 | −$0.11149 | −$0.09244 |
| Validation | Positive signed volume | +$0.09318 | −$0.11811 | −$0.02492 |
| Validation | Control | +$0.02496 | −$0.10899 | −$0.08403 |

Price movement drove the validation improvement despite slightly
greater execution drag. The exploration price move had the opposite
sign and trailed the control. These price moves are conditional on
the modeled fills. The script reconciles all rows to the original
trace.

Reproduce with `uv run python data/v1-afternoon-signed-volume-divergence/price_attribution.py`.

## Earlier archive replication

Replay the unchanged decision and execution rules on the existing
2022–2024 XLF raw SIP research archive. Verify the reservation and
snapshot binding. Use the same fixed spread and report both
cohorts. The earlier archive has been used in other research, so
this provides a historical comparison.

| Cohort | Signals | Fills | Net | Net per fill | Unresolved exits |
| --- | ---: | ---: | ---: | ---: | ---: |
| Positive signed volume | 47 | 46 | −$5.33 | −$0.11592 | 0 |
| Control | 179 | 176 | −$16.51 | −$0.09379 | 0 |

The earlier result matched exploration in direction. The rule lost
money and trailed the comparison per fill. Reproduce with
`uv run python data/v1-afternoon-signed-volume-divergence/earlier.py`.
