# Midday XLF reversal after a prior down session

Register before computing. On the existing midday replay's eligible
sessions, use a long XLF signal when its immediately preceding regular
session closed below its own open. Use the completed first and last
regular minutes of that previous session and require positive volume
and timely availability. The comparison uses other eligible days.

Reuse the Phase 2 sector-leadership screen's 13:00 ET decision,
resting entry, 15:55 exit, and fixed costs. Its common eligibility
includes a nonpositive SPY move from the open to 13:00. Require a
positive candidate net, higher net per fill, and no unresolved exit
in both examined splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 65 | −$9.06 | −$0.139 | −$0.119 |
| Validation | 18 | −$2.42 | −$0.134 | −$0.084 |

All modeled entries that filled also exited. The candidate lost
money and lagged the comparison per fill in both splits, so it
stops at the one-share screen. Reproduce with
`uv run --no-sync python data/v1-midday-prior-session-reversal/screen.py`.

## Paired morning and midday fills

Register before computing. On dates where the prior-session signal
fired and both the existing 10:00 and 13:00 resting entry paths
filled, compare net using their common 15:55 exit. Also count
one-window fills. This retrospectively conditions on midday SPY
eligibility and the realized fills.

| Split | Paired fills | 10:00 net | 13:00 net | 13:00 fills with better net |
|---|---:|---:|---:|---:|
| Exploration | 65 | −$17.41 | −$9.06 | 42 |
| Validation | 18 | −$5.24 | −$2.42 | 14 |

One further exploration session filled only at 10:00. There were
no midday-only fills. The paired differences exactly matched the
entry cap differences. Waiting improved the average paired net
by $0.128 and $0.157, respectively. Both schedules still lost money.
Because this comparison uses the 13:00 eligibility filter, it cannot
serve as a tradable 10:00 strategy.

Reproduce with
`uv run --no-sync python data/v1-midday-prior-session-reversal/timing.py`.
