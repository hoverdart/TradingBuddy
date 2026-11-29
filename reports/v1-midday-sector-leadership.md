# Midday sector leadership screen

Register before replay. On full sessions with SPY at or below its
opening price at 13:00 ET, test a long XLF entry when XLF is above
its own open. Compare against sessions when both are at or below
their opens. Require completed, positive-volume and causally
available bars through 13:00 in both instruments.

Use the same one-share resting limit, 13:02–13:30 execution window,
15:55 scheduled exit, spread, slippage and fees as the midday
market-turn screen. This preliminary comparison excludes account
sizing and stops. Require positive net, more net per fill than the
control and no unresolved exit in both approved splits before an
account experiment. No forward or holdout data.

## Results

| Window | Candidate fills | Candidate net | Candidate net per fill | Control net per fill |
|---|---:|---:|---:|---:|
| Exploration | 43 | −$6.81 | −$0.1584 | −$0.1160 |
| Validation | 9 | −$0.47 | −$0.0523 | −$0.1182 |

The challenger lost money in both windows and underperformed the
control per fill in exploration. No exit was unresolved. It did not
reach account replay. Reproduce with
`uv run --no-sync python data/v1-midday-sector-leadership/screen.py`.
