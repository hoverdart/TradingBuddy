# Prior-session volume confirmation

Register before computing. Among XLF sessions whose preceding
session closed above its own open, test whether the next intraday
trade performs better when the prior session's regular volume
exceeds the median of the five sessions before it. Use adjacent
full sessions for the six lagged volume inputs and require every
regular bar, positive volume, and timely availability. Compare
with other eligible prior-up dates.

Use the fixed XLF Phase 2 10:00 resting opportunity set, 15:55
exit and original costs. Require positive net and a per-fill
advantage in both examined splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 77 | −$7.58 | −$0.098 | −$0.165 |
| Validation | 18 | +$0.36 | +$0.020 | −$0.299 |

The candidate improved on other prior-up dates in both splits.
The exploration loss failed the positive-net gate, so the rule
does not advance to portfolio replay. Reproduce with
`uv run --no-sync python data/v1-prior-session-volume-confirmation/screen.py`.

## Earlier chronological replication

Register before computing. Apply the same six-session volume rule
to the full 2022–2024 Phase 2 archive. Reuse the existing earlier
10:00 resting executions, including their stricter three-adjacent-
close eligibility for both cohorts. Keep the candidate, comparison,
and positive-net requirement fixed.

The rule lost $11.99 on 104 fills ($0.115 per fill). The comparison
lost $8.32 on 132 fills ($0.063 per fill). The recent relative
advantage reversed in the earlier archive, so the rule also failed
the chronological screen.

Reproduce with
`uv run --no-sync python data/v1-prior-session-volume-confirmation/earlier.py`.
