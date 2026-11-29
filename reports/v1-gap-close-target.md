# XLF gap-down recovery with a prior-close target

Register before computing results. Keep the same filled resting entries
from the barrier-exit screen and the same 0.50% downside barrier. Replace
the fixed upside barrier with the prior regular-session close, a price
already known at entry. Check completed closes after the visible fill.
Reach or exceed the prior close to trigger a target exit. If the prior
close is already at or below the cap, skip the entry for having no
positive target distance. The existing barrier data-gap, later adverse
execution, scheduled flatten, fees and cost rules apply.

Report candidate and small-gap control results and compare each with the
original scheduled exit on the same eligible fills. Require positive
net and higher net per fill than control on both examined splits. This
one-share follow-up does not use the reserved windows.

## Results

| Split | Eligible gap-down fills | Scheduled exit on same fills | Prior-close target | Target / stop / scheduled |
|---|---:|---:|---:|---:|
| Exploration | 33 | −$4.60 | −$3.32 | 6 / 17 / 10 |
| Validation | 13 | +$3.43 | +$0.90 | 8 / 3 / 2 |

Four exploration and two validation gap-down fills had a prior close
at or below the cap and were excluded by the registered rule. Control
per-fill net was −$0.109 in exploration and −$0.133 in validation.
Candidate per-fill net was −$0.101 and +$0.069. The candidate still
fails the positive-net exploration gate. All eligible exits resolved.
Per-fill evidence is under `data/v1-gap-close-target/`.
