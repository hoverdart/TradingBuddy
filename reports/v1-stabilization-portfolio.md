# Market-stabilization portfolio replay

Freeze this follow-up before running it on exploration and validation.
Use the exact previously registered XLF gap-down and SPY stabilization
signals and existing candidate/control cohort assignments. The comparison
uses independent $1,000 cash accounts for the candidate, other gap-down
sessions, and cash. Carry T+1 settlement and the existing account-level
daily, weekly and drawdown risk state between exchange sessions.

At the 10:00 decision, size with the original cap, settled cash, 30%
position and 0.20% planned-loss budgets, and estimated sell fees at the
cap. The protective stop is 0.50% below the cap, using the original gap
magnitude as the risk distance. One resting entry attempt per eligible
session uses the existing trade-through proxy and expiry at 10:30. A
later visible minute close at or below the stop queues an adverse sell on
the bar ending two minutes later. Existing account risk halts also request
a protective sell. Otherwise queue the scheduled exit at 15:53 with fill
at 15:55. Incremental risk marks begin when a fill is visible. The entry
bar cannot itself trigger the protective price stop. A missing or unusable
bar after entry leaves the position unresolved and ends the arm. Use frozen
5 bps slippage per side, spread and sell fees. No profit-stop overlay.

Advancement requires positive candidate net, higher net per closed trade
than the gap-down control, and no unresolved position or terminal risk
halt in both splits. Report cash as a zero-net baseline and all execution
and risk events. These previously examined splits do not establish
confirmation. Neither reserved window is in scope.

## Results

| Split | Arm | Closed trades | Net | Net per closed trade | Terminal halt |
|---|---|---:|---:|---:|---|
| Exploration | Stabilization | 21 | −$15.84 | −$0.7544 | None |
| Exploration | Gap-down control | 16 | −$1.48 | −$0.0924 | None |
| Exploration | Cash | 0 | $0.00 | unavailable | None |
| Validation | Stabilization | 7 | +$8.80 | +$1.2568 | None |
| Validation | Gap-down control | 8 | −$1.12 | −$0.1398 | None |
| Validation | Cash | 0 | $0.00 | unavailable | None |

The portfolio replay fails the exploration gate. In exploration, the
candidate's 11 stop exits lost $18.50 combined and its ten scheduled
exits gained $2.65. In validation, two stops lost $3.52 and five scheduled
exits gained $12.32. These exit cohorts are descriptive. Their comparison
does not isolate the causal effect of removing the stop. The ledger
reconciled every arm to its trade totals and no positions were unresolved.
The runnable research replay and per-trade events are in
`data/v1-stabilization-portfolio/`. Both reserved windows stayed sealed.
