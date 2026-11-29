# Forward observation capacity

Register before computing. Use closed model trades per scored date in
exploration, validation, and the later historical replay. For each
observed rate separately, calculate expected closed trades and the
chance of at least 20 in 126 independently scored opportunities under
a fixed-rate binomial assumption. Also show the pooled rate scenario.
Treat 126 as a generous number of scored opportunities because the
calendar includes sessions that may be skipped. This is descriptive
planning, not a forecast or a change to the published gate.

## Results

| Historical rate used | Closed trades / scored | Expected in 126 | Model probability of 20 or more |
|---|---:|---:|---:|
| Exploration | 8 / 328 | 3.07 | Below 0.001% |
| Validation | 1 / 82 | 1.54 | Below 0.001% |
| Later historical | 6 / 40 | 18.90 | 42.93% |
| Pooled | 15 / 450 | 4.20 | Below 0.001% |

The unusually active later interval is the only observed rate that
puts the evidence floor within ordinary reach under these assumptions.
The model's decisions clustered, so independent fixed-rate trials do
not describe observed dependence or regime changes. The figures
illustrate sensitivity to trade frequency and do not justify changing
the frozen test or treating an insufficient sample as failure. No new
market bars were accessed. The calculation is under
`data/v1-opening-structure-observation-capacity/`.
