# SPY-confirmed opening breakout

Register before replay. Use the first XLF closing-price cross above
its first 30-minute range high after 10:00 and through 11:00 ET.
Require SPY to be above its own first 30-minute high at that same
completed bar for the challenger. Use all first XLF breakouts
as the control. Permit at most one attempt per day. Require
continuous, available, positive-volume inputs.

In the one-share screen, use adverse entry bar high after the
two-minute execution interval, subject to the usual cap, and the
signal bar low as stop. Trigger a timed exit after 20 minutes from
fill, or on the first completed post-fill close at or below the
stop. Execute the exit two minutes later at the modeled adverse
low. Keep existing XLF spread, 5 bps slippage and fees. Require
positive net and net per fill above control in both approved splits.
No forward or holdout data.

## Results

| Split | SPY-confirmed fills | SPY-confirmed one-share net | Confirmed net per fill | All breakouts net per fill |
|---|---:|---:|---:|---:|
| Exploration | 33 | −$4.40 | −$0.1332 | −$0.1257 |
| Validation | 7 | −$0.91 | −$0.1305 | −$0.1310 |

The confirmation filter lost money in both splits and did not
materially improve validation net per fill. The screen conditions
on complete observed windows for both arms. The challenger failed
the advance criteria. Reproduce with
`uv run --no-sync python data/v1-confirmed-opening-breakout/screen.py`.
