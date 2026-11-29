# Opening model with a one-risk-unit profit trigger

Register before fitting. Keep the ten opening features, 10:00 decision,
resting entry, protective stop and scheduled exit. Add a profit
trigger when a completed post-entry close reaches the entry cap plus
the initial cap-to-stop distance. Submit the simulated exit intent at
that close and keep the existing two-minute interval and adverse
exit price. The target is fixed by the trade's opening risk distance.

Fit the original ridge recipe on earlier 2022–2024 one-share net labels
under this exit logic. Require positive realized one-share net and a
per-scored-date advantage over always attempt in both exploration and
validation before portfolio replay. Later, forward and holdout data
are outside scope.

## Results

The challenger gained $0.67 on three one-share exploration fills
and attempted zero entries over 82 validation dates. It failed the
positive-net validation gate and did not advance to account replay.
Reproduce with
`uv run --no-sync python data/v1-opening-risk-unit-target/screen.py`.
