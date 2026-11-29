# XLF all-signal diagnostic

## Method registered before running

Use the frozen H1 and H2 predicates on approved exploration and validation
SIP minute bars. Evaluate each hypothesis on its own regular-session decision
grid. Skip early closes. A decision requires a current completed nonzero-volume
minute and the history required by its predicate. Count signals independently
of sizing, account state, the entry cap, fills, and risk halts.

Measure close-to-close movement in basis points at 5, 20, and 60 minutes.
These horizons represent a short reaction, the registered holding horizon,
and a slower reaction. Require complete, available, nonzero-volume minute
bars through the endpoint. Never extend an observation into the next session.

For each horizon, pair each signal with the nearest eligible non-signal
decision on the same session and hypothesis grid within 15 minutes before
or after. Break ties toward the earlier time. Controls can be reused. Match
on timestamps and bar availability without using the observed price movement.
Report signal counts, matched pairs, mean and median movement, direction
frequency, and the mean paired difference. This is a descriptive diagnostic
on previously examined data. Overlapping windows and reused controls make
the pairs dependent. Close marks are price observations for the diagnostic.
The frozen strategy, costs, and holdout are outside the scope of changes.

## Results

The scan found 1,592 signals. Every filled primary strategy entry in the
frozen replay appeared in the reconstructed signal set.

| Split | Signal | Signal count | 5-minute difference | 20-minute difference | 60-minute difference |
|---|---|---:|---:|---:|---:|
| Exploration | H1 breakout | 1,017 | −4.93 bps | −4.87 bps | −5.00 bps |
| Validation | H1 breakout | 160 | −6.35 bps | −5.70 bps | −6.13 bps |
| Exploration | H2 wick rejection | 323 | −0.95 bps | −0.09 bps | −0.57 bps |
| Validation | H2 wick rejection | 92 | +1.46 bps | −0.67 bps | +0.70 bps |

Differences are mean signal movement minus mean paired non-signal movement.
All signals matched at 5 and 20 minutes. At 60 minutes the matched counts
were 969, 144, 290, and 85 in table order. The remaining signals lacked a
complete forward window for that horizon.

At 20 minutes H1 averaged +1.32 bps in exploration and +1.96 bps in
validation in absolute close movement. H2 averaged −0.10 and −0.23 bps.
Nearby H1 non-signal windows can start just before the breakout and include
the breakout move itself. This comparison describes movement after the
signal close and does not establish a causal advantage for the controls or
a case for reversing H1. H2's differences were small and changed sign
across splits at the 5- and 60-minute horizons.

Pair-level outcomes, medians, and direction frequencies are in
`data/all-signal-diagnostic-v1/diagnostic.json`. No holdout data was accessed.
