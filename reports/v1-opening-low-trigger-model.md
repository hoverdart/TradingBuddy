# Opening model with a completed-low stop trigger

Register before fitting. Keep the original opening features, training
dates, entry terms and protective stop price. Trigger the exit when
a completed post-entry minute reports a low at or below the stop.
The low is evaluated only after the bar is visible. Keep the
two-minute interval to execution, adverse exit price and scheduled
fallback. Use the original costs and positive expected-net rule.

Require positive one-share net and superior net per scored date in
both approved splits before portfolio replay. No later, forward or
holdout data.

The one-share screen passed (+$0.19 and +$0.44). Register the
same trigger in the existing stateful portfolio with the original
sizing, settlement and halts. Require positive net, better net per
trade than always attempt, and no terminal halt in both splits.

## Portfolio results

The candidate lost $1.64 on nine exploration trades and earned
$1.82 on the same single validation trade as the original model.
Neither candidate account hit a halt. Always-attempt lost $30.93
and $29.52 before its drawdown halts. The changed trigger failed
the exploration portfolio gate. The fits and event traces are under
`data/v1-opening-low-trigger-model/`.

## Exit attribution

Replay both saved entry sets with both stop triggers. The original
and revised account traces reproduced exactly.

| Exploration entry set | Closed trades | Close trigger net | Low trigger net |
|---|---:|---:|---:|
| Original fit | 8 | +$0.116 | +$0.056 |
| Low-trigger fit | 9 | −$1.579 | −$1.639 |

The changed trigger reduced net by about six cents on either entry
set. Most of the model's deterioration came from its extra March
7, 2025 entry, which lost $1.70 with the original exit. All four
validation runs shared the same +$1.82 trade. Reproduce with
`uv run --no-sync python data/v1-opening-low-trigger-model/attribution.py`.
