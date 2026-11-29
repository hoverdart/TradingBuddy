# Execution cost attribution for the pre-2020 replication

Register before running. Hold each fitted model's 2018–2020 attempt dates
fixed. Compare original modeled spread plus 5 bps per side, modeled
spread alone, and zero modeled spread or slippage. Preserve regulatory
fees, cap, sizing, settlement and risk. Reconcile original net and counts
exactly. Entry qualification can improve as costs fall, so report
counts and net rather than interpreting the changes as fixed-trade
fee subtraction. Only the already examined replication data are used.

## Results

| Fit | Original net | Spread only | Zero modeled spread or slippage | Trades in each run |
|---|---:|---:|---:|---:|
| Combined | −$10.14 | −$7.84 | −$7.39 | 21 |
| Signed volume | −$10.39 | −$8.32 | −$7.91 | 19 |

No additional orders filled in the lower-cost scenarios, and all
six runs completed without a risk halt. Zero modeled friction still
left material losses, so the spread and slippage assumptions do not
explain the failed replication. Reproduce with
`uv run --no-sync python data/v1-pre2020-opening-replication/cost_audit.py`.
