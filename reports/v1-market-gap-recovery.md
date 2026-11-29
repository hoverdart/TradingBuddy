# XLF recovery after a broad-market gap down

Register before computing results. At the original 10:00 ET decision,
buy XLF when SPY opened at least 0.50% below its prior exchange-session
close. SPY serves as context only. On other dates with valid context,
run the same execution attempt as a control. Use the previously defined
resting XLF limit at the original decision cap, strictly later execution
window ending 10:30, and adverse exit ending 15:55. Retain one-share
sizing, fees, spread and slippage. The choice of 0.50% inherits the
earlier gap definition. Show positive net and a per-fill advantage on
both previously examined splits to advance. Portfolio risk and settlement
are outside this one-share screen. Reserved windows remain excluded.

## Results

| Split | SPY gap-down XLF fills | Net | Candidate / control net per fill |
|---|---:|---:|---:|
| Exploration | 38 / 40 | −$1.42 | −$0.0374 / −$0.1331 |
| Validation | 12 / 13 | −$0.20 | −$0.0168 / −$0.1639 |

The signal improved per-fill results relative to the non-gap controls on
both splits, and the resting variant improved on the corresponding
single-minute execution totals (−$5.06 and −$0.91). The resulting absolute
net remained negative in each split. No portfolio replay advances from
this screen. Dates and snapshot checksums are recorded in
`data/v1-market-gap-recovery/screen.json`.
