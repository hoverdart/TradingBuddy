# Historical quote audit of scheduled XLF exits

Register before reading exit quotes. Use the same sampled exploration dates
as the resting-entry quote audit, restricted to filled entries. For each
scheduled exit compare the adverse simulated sell price to the last
uncrossed, positive SIP bid of at least one share in the one second before
15:54 ET. Use the lower bid if several updates share the latest timestamp.
Report unavailable quotes and the median signed price difference by cohort.
Reconcile the stored one-share exit net against the frozen fee formula
before comparing prices.

This compares an exchange-timestamped quote to a modeled price. Historical
receipt, routing and actual fills remain unobserved. No alternative fills
enter the strategy's results. Neither reserved window is in scope.

## Results

| Cohort | Valid quote / audited exits | Bid above modeled exit | Median bid advantage |
|---|---:|---:|---:|
| Gap down | 6 / 6 | 6 / 6 | 7.46 bps |
| Small-gap control | 50 / 50 | 50 / 50 | 7.79 bps |

The modeled sale was below the displayed bid on all sampled dates. The
difference combines the adverse minute low and the fixed spread and
slippage adjustment. It was similar in both cohorts. The sampled gap-down
coverage remains too narrow to change the strategy gate. All modeled net
values reconciled exactly. The script and observed quote timestamps are
under `data/v1-resting-exit-quote-audit/`.
