# Opening model with signed minute volume

Register before fitting. Add one feature per instrument to the frozen
ten-variable opening model. Sign each of the first 30 minutes' volumes
by that minute's close minus its open, then divide the sum by total
opening volume. Flat minutes contribute zero. This is an OHLCV proxy
for directional pressure. Keep the model's existing complete-bar and
availability requirements.

Use the same 2022–2024 training slice, stop-aware labels, normalization,
ridge penalty, and positive-score decision. Require positive realized
one-share net and higher net per scored date than always attempt in
both approved splits before portfolio replay. Do not use the later,
forward, or original holdout data.

The one-share screen passed with +$0.88 on nine exploration fills and
+$0.44 on one validation fill. Before replay, register the same
opening-range stop, sizing, costs, and independent $1,000 accounts as
the original model. Require positive net, better net per trade than the
always-attempt arm, and no terminal halt or unresolved exit on both splits.

## Portfolio results

| Split | Candidate closed trades | Candidate net | Always-attempt net | Cash |
|---|---:|---:|---:|---:|
| Exploration | 9 | +$4.86 | −$30.07 | $0.00 |
| Validation | 1 | +$1.82 | −$29.16 | $0.00 |

The candidate completed both splits without a halt and met the
numerical replay gate. The controls halted on drawdown. Seven exploration
signals overlap the original model. This fit adds two dates and drops
one. The validation signal and realized net are identical. The result
identifies a challenger, with no independent validation evidence of
incremental value. The fit and portfolio traces are under
`data/v1-opening-signed-volume-model/`.

## Examined later-window diagnostic

On 40 eligible dates in the September–November 2026 extract, the
signed-volume challenger removed one primary-model attempt on
November 9 that had expired without a fill. It added no new attempts.
All six closed trades and their realized net contributions matched the
primary replay exactly. Both portfolios finished at +$5.18 after modeled
costs with no halt. This diagnostic leaves the exploration improvement as
the sole observed difference in realized results. See
[v1-opening-signed-volume-later.md](v1-opening-signed-volume-later.md)
for the registered diagnostic and
`data/v1-opening-signed-volume-later/` for the replay.

## Exploration trade attribution

The seven shared trades had identical realized net in both traces. The
challenger added a +$2.56 trade on December 20, 2024 and a +$3.59 trade
on April 24, 2025. It dropped a +$1.40 primary-model trade on April 11,
2025. These changes account for the entire +$4.74 improvement.
April 24 contributed 76% of it. Excluding that realized contribution
leaves +$1.16 of improvement as trace arithmetic. This calculation
does not rerun sizing or account state. The attribution is reproducible
from the stored traces with
`python3 data/v1-opening-signed-volume-attribution/audit.py`.
