# Opening model with a trailing protective stop

Register before fitting. Keep the original ten features, entry and
risk distance. Start with the opening-range low as the stop.
After the entry is visible, raise the stop to the highest completed
close since entry minus the initial cap-to-stop distance, whenever
that is higher. Trigger on a completed post-entry close at or below
the trailing stop. Retain the two-minute interval, simulated adverse
exit price, 15:55 fallback, and the original modeled costs.

Train the original ridge recipe on 2022–2024 outcomes and score
exploration and validation without refitting. Require positive
one-share net and a per-date advantage over always attempt in
both before portfolio replay. No later, forward or holdout data.

The one-share screen passed in both splits. Before portfolio replay,
register the same trailing rule in the original cash-account runner.
Use the initial stop for sizing, unchanged risk halts, and independent
$1,000 accounts. Require positive net, a per-trade advantage over always
attempt, and no terminal halt in both splits.

## Results

| Window | Model net (closed trades) | Always-attempt net |
|---|---:|---:|
| Exploration | +$0.86 (12) | −$30.76 |
| Validation | +$1.82 (1) | −$29.61 |

The candidate completed both windows without a halt or unresolved
exit. Both controls halted on drawdown. The model cleared the
historical portfolio gate, but the sole validation date was again
April 2, 2026 and its portfolio outcome matched the original model.
This is another historical variant with no independent positive
validation trade. Fit and replay are under
`data/v1-opening-trailing-stop-model/`.

## Examined later-window attribution

Both fits selected the same seven attempts on 40 eligible dates
in September–November 2026. Each exit configuration closed the
same six trades. The original stop finished at +$5.18 and the
trailing stop finished at −$0.02 with either fit. No account
halted. Identical signals isolate the drop to the exit change in
this simulation. It does not support switching the forward exit.
See the [registered diagnostic](v1-opening-trailing-stop-later.md)
and `data/v1-opening-trailing-stop-later/`.

The entire difference came from November 4. The earlier trailing
exit realized −$0.29, while the original scheduled exit realized
+$4.90. The other five realized outcomes were unchanged.

## Exploration and validation exit attribution

Use both saved entry sets with both registered exit runners. The two
original portfolio traces reconciled exactly.

| Exploration entry set | Closed trades | Fixed stop net | Trailing stop net |
|---|---:|---:|---:|
| Original fit | 8 | +$0.12 | −$1.24 |
| Trailing-stop fit | 12 | +$1.50 | +$0.86 |

The refitted signal set was stronger in exploration under either exit,
while the trailing stop reduced net for both sets. All four validation
arms shared the single +$1.82 trade, and no account halted. This
describes the examined period without selecting a new forward arm.
Reproduce with
`uv run --no-sync python data/v1-opening-trailing-stop-model/attribution.py`.
