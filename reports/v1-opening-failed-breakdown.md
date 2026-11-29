# Opening-range breakdown and reclaim

Register before replay. After 10:00 ET, require XLF to close strictly
below its first 30-minute low, then select its first completed close
back at or above that low through 11:00. The challenger additionally
requires SPY to be above its own opening-range low at the reclaim.
Compare with all XLF reclaims, including those without confirmation.

Use the same one-share capped entry, 20-minute target, signal-bar
stop, adverse prices, fees and cost assumptions as the confirmed
breakout screen. Require positive net and higher net per fill than
the control on both approved splits before portfolio replay.
Exclude the original holdout and prospective window.

## Results

| Split | Confirmed fills | Confirmed one-share net | Confirmed net per fill | Control net per fill |
|---|---:|---:|---:|---:|
| Exploration | 33 | −$4.73 | −$0.1433 | −$0.1332 |
| Validation | 7 | −$0.76 | −$0.1079 | −$0.1174 |

The challenger lost money in both windows and underperformed
the control in exploration. It did not advance. Reproduce with
`uv run --no-sync python data/v1-opening-failed-breakdown/screen.py`.
