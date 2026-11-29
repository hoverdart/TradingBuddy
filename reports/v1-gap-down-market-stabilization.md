# XLF gap-down recovery after early market stabilization

Register before computing results. Use all existing XLF gap-down
opportunities in each research split. At the 10:00 ET decision, define
market stabilization as SPY's 10:00 close strictly above its regular-session
open. Require on-time, positive-volume SPY bars for the first 30 minutes.
Use other gap-down dates with valid SPY inputs as the control. The trend
filter is defined by direction without a fitted threshold.

Reuse the frozen resting-limit XLF entry results and scheduled bar exits
on every date. Use one share, the same cap and fees, and zero for no fill.
The screen requires positive net and higher net per fill than the control
on both splits. It does not model portfolio risk or settlement. The
already examined splits provide exploratory evidence. Both reserved
windows are excluded.

## Results

| Split | Stabilized fills / opportunities | Stabilized net | Stabilized / control net per fill |
|---|---:|---:|---:|
| Exploration | 21 / 21 | +$2.13 | +$0.1016 / −$0.1841 |
| Validation | 7 / 7 | +$1.62 | +$0.2317 / +$0.1070 |

This candidate met the registered preliminary screen in both splits.
The comparison consists of 28 candidate fills in total. Both splits have
already informed research, and validation contributes only seven candidate
fills. The result warrants a complete frozen portfolio implementation and
replay with settlement and risk controls before one-time testing on fresh
data. It does not establish a confirmed strategy. The script, hashes and
per-date cohorts are in `data/v1-gap-down-market-stabilization/`.
