# Frequency-matched walk-forward model audit

Register before calculating random outcomes. Use only the existing scored
research predictions. For each split and ISO week, draw without replacement
the same number of scored dates as the model attempted in that week.
Run 10,000 independent draws using seed 20261128. Keep observed capped
execution results, including zero for no fill, and report modeled net,
random median and central 95% interval, fill counts and the fraction of
draws meeting or exceeding model net. Also report an unconditional
frequency-matched comparison within each split as a secondary diagnostic.

Matching counts retrospectively is an attribution tool. A live baseline
could not know how often the model would decide to trade later in a week.
This does not create a new trading policy or an independent confirmation.
No reserved data are in scope.

## Results

| Split | Weekly-matched attempts | Model net | Random median | Random central 95% | Random ≥ model |
|---|---:|---:|---:|---:|---:|
| Exploration | 42 | −$6.63 | −$4.81 | −$10.82 to +$1.17 | 71.14% |
| Validation | 6 | +$0.79 | −$0.24 | −$1.69 to +$1.32 | 9.91% |

Weekly matched random draws had median fill counts of 41 and 6,
respectively. With split-only matching, 77.93% of random draws matched
or exceeded the model in exploration and 3.77% in validation. The apparent
validation advantage weakened when accounting for the weeks the model
traded. It rested on six fills, and the model still failed its exploration
profitability gate. The reproduction script and output are under
`data/v1-walk-forward-frequency-audit/`.
