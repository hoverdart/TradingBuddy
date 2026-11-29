# Earlier four-sector rotation by frozen expected net

Register before computing. Use the six saved sector fits and
the two XLF fits trained on 2018–2020, with no model updates.
Within each recipe, compare the four frozen one-share dollar
forecasts at 10:00. Attempt the highest strictly positive score,
breaking ties in the existing liquidity order. Stay in cash
when every forecast is nonpositive. Score only common dates
with comparable historical labels in all four sectors.

Compare with cash and a uniform selection among the sectors
having positive scores on that same day. Keep the same costs,
caps, stop-aware labels, and 20-fill floor. Require positive
net and greater net per date than the uniform-positive control
before whole-share portfolio replay. This tests allocation
among the already fixed models on an examined historical span.

| Recipe | Common dates | Rotation fills | Rotation net | Uniform-positive expected net |
|---|---:|---:|---:|---:|
| Combined | 498 | 62 | −$16.57 | −$13.59 |
| Signed volume | 498 | 65 | −$17.80 | −$14.59 |

There were 25 combined and 28 signed-volume dates with more than
one positive sector forecast. Those are the dates where ranking
could change the choice relative to the control. Both rotations
lost money and lagged the matched control, despite clearing the
fill floor. Neither advanced.

Reproduce with
`uv run --no-sync python data/v1-earlier-sector-chronological-models/rotation.py`.

## Majority confirmation

Register before computing. Require strictly positive forecasts
for a majority of the four sectors before selecting the same
highest forecast. Use the frozen rotation records and compare
with uniform choice among positive sectors on the retained
dates. Keep the existing advancement requirements.

| Recipe | Majority fills | Majority net | Uniform positive, same dates |
|---|---:|---:|---:|
| Combined | 9 | −$6.15 | −$5.12 |
| Signed volume | 11 | −$7.65 | −$4.56 |

Neither majority-confirmed rule cleared the fill floor, positive
net, or relative performance conditions. Both also lost more per
attempt than on the other attempts in their original rotation.
Reproduce with
`uv run --no-sync python data/v1-earlier-sector-chronological-models/rotation_majority.py`.

## Entry-price-normalized ranking

Register before computing. Divide each positive one-share forecast
by that sector's observable 10:00 entry cap. Rank by this normalized
forecast. Keep exactly the original rotation dates, positive-score
eligibility, tie order, execution labels, costs, and matched uniform
control. Use the same advancement requirements.

| Recipe | Days with a different sector | Original rank net | Cap-normalized rank net | Uniform-positive net |
|---|---:|---:|---:|---:|
| Combined | 6 | −$16.57 | −$18.35 | −$13.59 |
| Signed volume | 6 | −$17.80 | −$16.26 | −$14.59 |

Eligibility and the uniform reference reconciled exactly.
Normalization improved signed volume and worsened combined.
Both still lost money and lagged the uniform-positive control,
so neither advanced.

Reproduce with
`uv run --no-sync python data/v1-earlier-sector-chronological-models/rotation_normalized.py`.
