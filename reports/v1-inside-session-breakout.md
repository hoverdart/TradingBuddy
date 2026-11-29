# XLF breakout after a contained prior session

Register before computing. A session is contained when its regular
high is at or below the previous regular high and its regular low
is at or above the previous regular low. At 10:00 ET, require XLF
to close strictly above the prior session's high. The candidate
takes these breakouts only after a contained session. The comparison
takes the same breakout after other prior sessions. Require all
expected regular minutes in both preceding sessions, with positive
volume and causal availability. Keep the existing Phase 2 resting
entry, scheduled exit, and modeled costs. Require positive net
and better net per fill than the comparison in both examined
splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 13 | −$3.04 | −$0.234 | −$0.158 |
| Validation | 1 | +$0.19 | +$0.191 | −$0.230 |

The candidate failed both criteria in exploration. The positive
validation result came from one fill. The rule stops at the
one-share screen. Reproduce with
`uv run --no-sync python data/v1-inside-session-breakout/screen.py`.

## Earlier chronological replication

Register before computing. Apply the same breakout and contained-range
rule to the 2022–2024 Phase 2 research expansion. Use the earlier
replay's existing common XLF entry and exit records, including its
three-adjacent-close eligibility requirement, for the candidate and
comparison alike. Keep the original cost assumptions. Report the
number of fills and net per fill for both groups.

Of 494 eligible earlier sessions, 138 had a 10:00 breakout and
22 also followed a contained session. The candidate lost $2.05
on 21 fills ($0.097 per fill). The comparison lost $14.27 on
112 fills ($0.127 per fill). The earlier sample improves the
fill count and still leaves the candidate negative after costs.
The existing reproduction command now writes the replication
results to `data/v1-inside-session-breakout/earlier.json`.

## Outcome concentration

Use saved filled candidate trades only. Report wins, losses, median
outcome, and the range of arithmetic totals after omitting one trade
at a time. Keep the three account windows distinct and omit the
leave-one-out calculation for the single validation trade.

Exploration had 3 wins and 10 losses, with a median loss of $0.164.
The earlier window had 4 wins and 17 losses, with a median loss of
$0.065. Dropping each trade in turn left exploration between
−$3.43 and −$1.98 and the earlier window between −$2.30 and −$1.59.
Validation had one winner. The replay export now emits the contained
flag as a JSON boolean so consumers can distinguish true and false.
Regeneration reproduced the previous aggregate figures exactly.

Reproduce with
`uv run --no-sync python data/v1-inside-session-breakout/concentration.py`.
