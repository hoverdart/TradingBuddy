# Frozen XLF model operating-cost sensitivity

Use stored primary combined-model portfolio results. Apply the existing
frozen $99/month modeled data-cost sensitivity pro rata by calendar days
for each examined window. Report the net that remains and the monthly
cost that would make each independent replay break even. Treat the
scenario as incremental cost allocated entirely to the model, with
the baseline remaining zero incremental cost. This is arithmetic on
historical simulations and does not change strategy results, risk
settings or the forward gate.

## Results

| Window | Trading net | Net with $99/month sensitivity | Break-even monthly allocation |
|---|---:|---:|---:|
| Exploration | +$0.12 | −$1,580.79 | $0.0073 |
| Validation | +$1.82 | −$394.18 | $0.4554 |
| Later historical | +$5.18 | −$186.22 | $2.6777 |

The scenario represents dedicated costs allocated in full to a $1,000
simulated account. No current subscription price, incremental user
expense, or scalable capacity is inferred. The positive trading
results depended on low incremental operating costs at this scale.
The trace and calculator are under
`data/v1-opening-structure-operating-cost/`. No new bars were read.
