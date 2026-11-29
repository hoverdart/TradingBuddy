# V1 slower XLF trend challenger

Registered November 28, 2026, before running this candidate. This is a
separate research experiment on the previously examined exploration and
validation dates. The v0 strategy registration is unchanged.

At 10:30 ET on a full session, compare the average of the most recent 30
completed minute closes with the preceding 30. Enter long when the recent
average is strictly higher. Require the full hour of visible, nonzero-volume
bars. Allow one attempt per session. Set the stop at 0.25% below the decision
close and the time exit at 60 minutes after the fill becomes visible.

Compare with cash and a seeded random-entry arm. On each eligible session
the random arm draws a 50% entry decision using seed 20261127 and the session
date. It shares the strategy's decision time, stop, 60-minute holding target,
sizing, and execution rules. Report realized exposure and fill differences.

Use the frozen v0 fill, entry cap, cost and risk assumptions including all
four slippage scenarios. Evaluate both existing research splits. Cash starts
at $1,000 independently in each arm and split. A candidate merits a fresh
confirmation experiment only if it beats cash and random in both splits at
the primary cost setting without a terminal halt. The current holdout is
outside the experiment.

## Results

At the primary 5 bps per-side slippage setting, net changes include the
modeled spread and regulatory fees. Exposure is time between recorded
entry and exit fills.

| Split | Arm | Net change | Sessions processed | Round trips | Exposure minutes | Terminal halt |
|---|---|---:|---:|---:|---:|---|
| Exploration | Cash | $0.00 | 334 | 0 | 0 | No |
| Exploration | Trend | −$29.57 | 252 | 53 | 2,396 | Drawdown |
| Exploration | Random | −$27.50 | 241 | 60 | 2,823 | Drawdown |
| Validation | Cash | $0.00 | 83 | 0 | 0 | No |
| Validation | Trend | −$14.83 | 83 | 18 | 528 | No |
| Validation | Random | −$7.24 | 83 | 10 | 359 | No |

The trend arm lost money at every modeled slippage setting on both splits.
The 10 bps scenario admitted fewer entries, so its smaller losses describe a
different set of trades. At the primary setting the trend arm failed the
preregistered confirmation criterion. Validation ran for the same sessions
across arms, with different realized exposure. Exploration arms stopped on
different dates.

All 24 scenario rows reconciled to the original split and configuration
hashes. Every filled entry decision was at 10:30 ET and each arm had at
most one filled entry per session. Reports are in
`data/replay-trend-exploration-v1/` and `data/replay-trend-validation-v1/`.
