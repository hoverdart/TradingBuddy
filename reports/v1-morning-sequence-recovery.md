# XLF morning sequence recovery

Register before computing outcomes. At 11:00 ET, buy after three strictly
down half-hours from the regular open, using the open and the 10:00, 10:30
and 11:00 closes. Compare against other mornings that end below their open,
so both groups have negative morning direction. Require all morning minutes
visible with positive volume and skip shortened sessions.

Use one share and the established resting-entry trade-through proxy at the
10 bps cap, beginning with the bar ending 11:02 and expiring at 11:30.
Sell at the adverse price of the bar ending 15:55, with frozen spread,
5 bps per side and sell fees. A data gap invalidates the simulated resting
attempt. Advance only for positive net and a per-fill advantage over the
control on both research splits. This is a screen without portfolio risk
or settlement. Reserved windows are outside scope.

## Results

| Split | Signal fills / eligible | Signal net | Signal / control net per fill |
|---|---:|---:|---:|
| Exploration | 41 / 42 | −$5.86 | −$0.1428 / −$0.1326 |
| Validation | 3 / 3 | −$1.10 | −$0.3676 / −$0.1385 |

The rule failed the gate in both splits. Validation contained three
eligible signal sessions. The script and per-date evidence are in
`data/v1-morning-sequence-recovery/`.
