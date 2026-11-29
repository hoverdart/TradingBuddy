# Opening model with beta-adjusted XLF inputs

Register before fitting. Estimate XLF beta to SPY using the preceding
20 paired close-to-close daily log changes, using 21 consecutive
available prior closes. Replace the two XLF direction features
(overnight gap and session-open-to-10:00 change) with the raw input
less that beta times the matching SPY input. Retain the other eight
features, including both raw SPY direction features. Reset this
context at each split. No missing close is filled.

Fit the unchanged once-trained ridge model with the existing
stop-aware outcomes and zero cutoff. Require positive one-share
net and an advantage over always attempt per scored date in both
approved splits before portfolio replay. No later, forward or holdout data.

## Results

The warm-up left 475 training rows and 308 exploration and 62
validation dates. The model produced no positive score in either
split. Always-attempt controls lost $37.66 and $9.12 respectively
in the one-share replay. The challenger tied cash with zero
trades, failed the gate, and did not enter portfolio replay.
Reproduce with
`uv run --no-sync python data/v1-opening-beta-adjusted-model/screen.py`.
