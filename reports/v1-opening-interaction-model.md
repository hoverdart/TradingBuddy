# Gap and market-recovery interaction model

Register before fitting. Keep the ten-feature stop-aware model and add
exactly one feature: XLF's overnight gap multiplied by SPY's 10:00
distance from opening-session VWAP. This allows the association of
market recovery with the XLF outcome to differ by the direction and
magnitude of the sector gap. Both inputs are known by the decision.

Use the 2022–2024 training slice, same normalization, ridge penalty
and positive predicted-net rule. Score only the original exploration
and validation. Require positive net and higher net per scored date
than always attempt in both. Do not fit other interactions or alter
the existing forward arms. Later historical, prospective and holdout
data are outside scope.

## Results

The new fit used 495 earlier dates. It produced precisely the same
trade decisions as the original ten-feature model on all 410 scored
dates: eight exploration attempts (+$0.50 one-share net) and one
validation attempt (+$0.44). The screen therefore recovers the same
candidate and supplies no additional independent strategy evidence.
The fitted coefficient and score changes are recorded under
`data/v1-opening-interaction-model/`. No separate portfolio replay
is needed for these identical decisions.
