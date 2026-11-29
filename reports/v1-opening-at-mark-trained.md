# Opening model trained for at-mark entry

Register before fitting. Use the original ten-feature 2022–2024 ridge
recipe and train against the one-share outcomes for entry at the
10:00 decision close rounded down to cents. Keep the existing
expiry, opening-range stop, adverse fill, spread, costs and
positive-score decision. Score exploration and validation without
refitting. Require positive net and better net per scored date
than always attempt on both before using the at-mark account runner.
No later, forward or holdout data.

## Results

The model used 490 training rows after excluding sessions where
the rounded decision mark did not exceed the opening-range low.
It attempted 18 entries and filled 14 for −$0.27 in exploration.
The sole validation fill gained $0.49. The model failed the
positive-net exploration rule and did not reach account replay.
The benefits of the lower cap with fixed historical signals did
not carry through to this refit. Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-trained/screen.py`.
