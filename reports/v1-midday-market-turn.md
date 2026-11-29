# XLF midday market-turn screen

Register before computing results. At 13:00 ET, consider full sessions
where SPY was below its own open at 10:00 and XLF remains below its own
open at 13:00. The candidate trades when SPY is now above its opening
price. The control trades when SPY has not recovered above its opening
price. Require complete, on-time, positive-volume minute observations
for both instruments through 13:00. No fitted threshold is used.

Apply a one-share resting limit at the original 10 bps cap during the
bars ending 13:02 through 13:30. Use the original trade-through model,
5 bps additional slippage, sampled spread, and adverse sale on the bar
ending 15:55 with frozen fees. Stop an entry attempt at an unusable bar.
Require positive net and better net per fill than control in both
existing research splits. This is a screen without account stops or
settlement. Reserved windows are out of scope.

## Results

| Split | Candidate fills / eligible | Candidate net | Candidate / control net per fill |
|---|---:|---:|---:|
| Exploration | 13 / 13 | −$1.42 | −$0.1091 / −$0.1324 |
| Validation | 4 / 4 | +$0.28 | +$0.0695 / −$0.1254 |

The per-fill comparison favored the candidate on both splits, but its
exploration net was negative. Validation contained only four candidate
trades. All modeled exits resolved. The strategy did not pass the gate.
The script and per-date records are under `data/v1-midday-market-turn/`.
