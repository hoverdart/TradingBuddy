# Frozen model feature-distance audit

Register before calculating feature distances. Reconstruct the ten
features for every scored date in the three examined model windows.
Verify the original forecast using frozen coefficients and scales.
Report how often any feature lies more than three training standard
deviations from its mean and the median standardized Euclidean distance
for selected versus unselected dates. Also report feature distance and
the largest absolute feature contribution for each selected date.
Three standard deviations is a descriptive reference, not a trading
rule. The audit does not fit, change, or filter the model. The forward
window and original holdout are excluded.

## Results

| Window | Selected dates beyond 3 SD | Unselected dates beyond 3 SD | Median distance selected / unselected |
|---|---:|---:|---:|
| Exploration | 5 / 8 | 17 / 320 | 5.14 / 2.56 |
| Validation | 0 / 1 | 8 / 81 | 5.49 / 3.04 |
| Later historical | 5 / 7 | 5 / 33 | 5.28 / 2.87 |

All 450 stored predictions reproduced. Selected dates were farther
from the training feature means. Ten of sixteen selected dates had at
least one feature outside the descriptive 3 SD reference. This does
not establish that those values are beyond the training range or that
they caused gains or losses. It shows that frequency and model
behavior can depend on atypical opening conditions. The feature and
contribution audit is under `data/v1-opening-structure-feature-distance/`.
