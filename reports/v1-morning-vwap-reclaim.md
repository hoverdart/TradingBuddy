# Morning VWAP reclaim with SPY confirmation

Register before replay. Between 10:01 and 11:00 ET, take the first
XLF close that crosses from at or below its session VWAP to above it.
Calculate volume-weighted typical price cumulatively from completed
bars. The challenger additionally requires SPY above its own VWAP
on the confirmed XLF bar. Use all first XLF reclaims as the control.

Use the existing one-share next-bar policy, original entry cap,
signal-bar protective stop, 20-minute exit target, fees and XLF costs.
Require positive net and higher net per fill than control in both
approved splits before portfolio replay. No forward or holdout data.

## Results

| Split | Confirmed fills | Confirmed one-share net | Net per confirmed fill | Net per unfiltered fill |
|---|---:|---:|---:|---:|
| Exploration | 60 | −$6.28 | −$0.1047 | −$0.1083 |
| Validation | 15 | −$1.78 | −$0.1187 | −$0.1272 |

SPY confirmation reduced losses per trade slightly in both windows,
but the strategy still failed the positive-net gate. This one-share
screen uses complete observed windows. Reproduce with
`uv run --no-sync python data/v1-morning-vwap-reclaim/screen.py`.
