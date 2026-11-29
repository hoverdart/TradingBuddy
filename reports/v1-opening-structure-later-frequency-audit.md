# Opening-structure later-window matched-frequency audit

Register before computing random outcomes. Use the now-examined September
30–November 27 historical replay's scored dates. Within each ISO week,
draw the same number of dates as the frozen model attempted, without
replacement. Replay each draw in an independent $1,000 account with
the frozen opening-range stop runner, cap, costs, settlement and risk.

Enumerate all possible weekly selections if there are at most 10,000.
Otherwise sample 1,000 combinations uniformly with seed 20261128.
Report mean and median closed trades, central 95% net range, and the
fraction of random outcomes at least as high as the model. Week-level
attempt counts are known retrospectively. This audit estimates the
contribution of date selection conditional on the model's weekly
activity. It is not a prospective trading control. The forward
protocol and the original sealed holdout remain outside this audit.

## Results

There were exactly 750 possible schedules matching the model's seven
weekly attempts. All 750 replays resolved. The model made $5.18 on
six closed trades. The random median was +$1.19 on six closed trades,
with a central 95% range of −$4.75 to +$7.78. Ninety-three schedules
(12.4%) matched or exceeded the model. The model beat the median on
matched activity but did not fall outside the central 95% range.
This is descriptive evidence from only six model trades and does
not change the frozen forward protocol. The code and full enumeration
are in `data/v1-opening-structure-later-frequency-audit/`.
