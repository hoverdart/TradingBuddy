# XLF prior-week regime screen

Register both candidates before computing outcomes. Compare the immediately
prior regular-session close with the close five sessions earlier in the
same split. Use complete, on-time closes and require a strictly positive
five-session change for the trend cohort. Its control consists of all other
eligible sessions. Inside the trend cohort, the pullback candidate requires
the most recent daily close below the previous daily close. Its control
consists of other trend dates. Signal inputs are fixed before today's open.

Use the current 10:00 close to set the original 10 bps cap. Enter on the bar
ending 10:02 ET and exit on the bar ending 15:55. Skip shortened execution
sessions. Apply one share, adverse high/low execution, the frozen spread,
5 bps per-side slippage and sell fees. Report eligible cases, fills, net,
and gross execution-window close movement. Require positive net and higher
net per fill than the paired control in both previously examined splits
before a portfolio replay. This screen omits portfolio stops and settlement.
Only the existing exploration and validation snapshots are in scope.

## Results

| Split | Candidate | Filled / eligible | Net | Candidate / control per fill | Mean gross close move |
|---|---|---:|---:|---:|---:|
| Exploration | Prior-week trend | 81 / 176 | −$14.44 | −$0.1783 / −$0.1828 | +0.21 bps |
| Validation | Prior-week trend | 16 / 34 | −$2.92 | −$0.1828 / −$0.1523 | −13.91 bps |
| Exploration | Pullback within trend | 25 / 57 | −$5.78 | −$0.2312 / −$0.1547 | −1.73 bps |
| Validation | Pullback within trend | 6 / 11 | −$1.90 | −$0.3169 / −$0.1023 | −1.50 bps |

Neither candidate met the gate. The trend rule was near flat before costs
in exploration and negative in validation. The pullback cohort lost before
costs in both splits and lagged its controls per fill. Per-date output is
under `data/v1-prior-week-regime/`. No reserved data was accessed.
