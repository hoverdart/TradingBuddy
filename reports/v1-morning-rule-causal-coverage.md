# Causal bar coverage in the three morning screens

Audit the previously run breakout, range reclaim, and VWAP reclaim
rules using only bars observable at each decision or simulated fill.
Stop scanning at the first missing or unavailable bar before a
signal. After a signal, record a missing entry observation explicitly.
After entry, classify missing observations encountered before the
exit as unresolved. Keep all thresholds, costs and time windows
fixed. Compare resolved trades against the saved complete-window
screens. No later or holdout data.

## Results

All 557 candidate/control rows matched the saved decisions, event
times, fills and realized outcomes exactly. No opening, signal,
confirmation, entry or exit observation failed in this replay.
Using complete observed windows rather than incremental checks
did not change the three historical conclusions on these inputs.
Reproduce with
`uv run --no-sync python data/v1-morning-rule-causal-coverage/audit.py`.
