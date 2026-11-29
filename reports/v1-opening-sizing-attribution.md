# Why three one-share passes failed portfolio replay

Reconcile the saved exploration screens and portfolio traces for three
challengers. Multiply the one-share outcomes by the actual portfolio
size for each matching trade. Adjust for the difference between
rounding fees once for the whole order and rounding them once per
share.

| Challenger | One-share net | Sized at portfolio quantities before fee adjustment | Fee rounding adjustment | Portfolio net |
|---|---:|---:|---:|---:|
| Filled-only training | +$0.20 | −$2.10 | +$0.52 | −$1.58 |
| Prior-session context | +$0.11 | −$3.08 | +$0.72 | −$2.36 |
| Relative opening volume | +$0.47 | −$0.75 | +$0.44 | −$0.31 |

All 27 fills reconciled individually to a tolerance of $0.000000000001.
Unequal sizing reversed the sign in all three cases. Fee rounding
partially offset the difference. The selected dates and implied exit
prices reconcile to the portfolio traces. Treat the one-share screen as
a screening step and use the portfolio replay to decide whether a
challenger meets the account-level gate. The audit reads saved traces
only. Reproduce with
`uv run --no-sync python data/v1-opening-sizing-attribution/audit.py`.
