# XLF gap-up pullback

Register before joining outcome cohorts. On a full session, require an
overnight XLF gap of at least +0.50% and valid opening-half-hour bars.
Buy when the 10:00 ET close is strictly below the first minute's open.
The control is the remaining gap-up dates with valid data. This asks
whether weakness after an initially positive overnight move improves
the entry, with no new numerical threshold.

Reuse the one-share resting window through 10:30, original cap, 15:55
exit, spread, slippage and fees. Compare total net and net per fill.
Advancement requires positive net and a per-fill improvement in both
previously examined splits. Account sizing and risk are a separate
portfolio gate. Both reserved windows are outside scope.

## Results

| Split | Candidate fills / eligible | Candidate net | Candidate / control net per fill |
|---|---:|---:|---:|
| Exploration | 16 / 17 | +$0.72 | +$0.0450 / −$0.2422 |
| Validation | 7 / 7 | −$0.73 | −$0.1044 / −$0.1616 |

The pullback improved results relative to other gap-up sessions, but
validation turned negative. Neither split had missing signal inputs.
The candidate failed the positive-net gate. Date-level outcomes and the
runnable script live under `data/v1-gap-up-pullback/`.
