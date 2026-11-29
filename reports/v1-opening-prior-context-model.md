# Opening model with prior-session context

Register before fitting. Add two strictly prior-session features per
instrument to the frozen ten-variable research recipe: return from the
close six exchange sessions ago to yesterday's close, and yesterday's
high-low range divided by its open. Require six successive usable
session closes from the same split and a complete positive-volume
regular-session bar sequence for the prior range. Both features are
available before the current opening.

Use the original 2022–2024 training dates, penalty, positive-score
decision and stop-aware labels. Score exploration and validation without
refitting. Require positive one-share net and more net per eligible
date than always attempt on both splits before portfolio replay.
Neither forward arm is changed. Do not read later or holdout bars.

## Preliminary result and portfolio gate

Training used 489 eligible dates. The one-share screen produced +$0.11
on ten exploration fills and +$0.44 on one validation fill. Before replay,
register the same position sizing, protective stop, timing, account limits,
and portfolio gate as the ten-feature model. Require positive net, more
net per trade than always attempt, and no terminal halt or unresolved
position on the two existing splits.

## Portfolio results

| Split | Candidate trades | Candidate net | Always-attempt net | Cash |
|---|---:|---:|---:|---:|
| Exploration | 10 | −$2.36 | −$28.12 | $0.00 |
| Validation | 1 | +$1.82 | −$27.37 | $0.00 |

The candidate failed the positive-net exploration gate after sizing.
The controls hit drawdown halts early, while the model completed both
splits. The one validation gain does not support advancement. The
reconciled trace is under `data/v1-opening-prior-context-model/`.
