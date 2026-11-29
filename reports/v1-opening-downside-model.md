# Downside-weighted opening model

Register before fitting. Test whether a model trained to penalize losing
trades selects fewer fragile opening signals. Use the existing
ten-variable opening structure and the same earlier 2022–2024 rows,
normalization, ridge penalty, and positive-score decision. Double the
magnitude of each negative training label. Leave positive and zero
labels as observed. Use this single weighting as the challenger.

Evaluate realized one-share net with original costs and exit assumptions.
Require positive net and greater net per scored date than always attempt
in both exploration and validation before running account-level replay.
Keep later historical, forward and holdout data outside this experiment.

## Results

The model used 495 training rows. It selected two of 328 scored
exploration dates. Both filled and together gained $0.99 under the
one-share assumptions. It selected none of the 82 scored validation
dates. The candidate failed the positive-net requirement on validation
and did not advance to account-level replay. The fit and decisions are
under `data/v1-opening-downside-model/`.
