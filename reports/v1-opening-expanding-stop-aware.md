# Expanding stop-aware opening model

Register before replay. Start with the original ten-feature fit on
2022–2024. For each eligible exploration and validation session,
refit on the same initial rows and all earlier eligible replay
outcomes. Add each outcome only after scoring its session. Keep
the original penalty, normalization, zero cutoff, costs and
stop-aware one-share execution assumptions. Keep the same split
eligibility and reset feature context at the boundary as before.
Carry training rows across it. Use no later, forward or holdout data.

Require positive one-share net and better net per scored date than
always attempt in both splits before account-level replay.

## Results

The expanding fit lost $0.13 on eight one-share exploration fills
and earned $0.44 on one validation fill. Validation chose the same
April 2 trade as the fixed fit. All 410 scored dates had a training
cutoff strictly before the scored date. The challenger failed
exploration and did not proceed to account replay. Reproduce with
`uv run --no-sync python data/v1-opening-expanding-stop-aware/screen.py`.
