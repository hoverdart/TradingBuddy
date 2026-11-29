# XLF breakout into the final hour

Test whether an XLF close at 15:00 ET above the high of the preceding
30 completed one-minute bars predicts continuation. Require all 31
bars to be usable by the decision. Compare with the other eligible
full sessions. Use the existing final-hour one-share entry cap,
15:02–15:30 trade-through entry, 15:55 adverse exit and costs.

On both approved historical windows require positive net, a lead in
net per fill over the comparison, and no unresolved candidate exit
before considering prospective evaluation. These windows have already
been used for other screens.

| Window | Signals | Candidate fills | Candidate net | Candidate net per fill | Control net per fill |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 12 | 11 | −$1.3775 | −$0.1252 | −$0.1223 |
| Validation | 0 | 0 | — | — | −$0.1215 |

There were no unresolved exits. The exploration cohort lost money after
modeled costs and trailed the control per fill. Validation had 83
eligible sessions and zero breakout signals. The rule failed the gate.

Reproduce with `uv run python data/v1-final-hour-range-breakout/screen.py`.

## First breakout after 15:00 protocol

At 15:00 ET fix the range high from the completed 14:30–15:00 interval
(bars ending 14:31 through 15:00). From 15:01 through 15:15 watch for
the first completed close strictly above the range. Compare against
an unconditional 15:00 attempt on the same eligible sessions. Allow
one attempt per rule and session. Use the same cap, start checking for
fills two minutes after decision, and stop at the common 15:30 cutoff.
Exit at 15:55 and retain the original model costs. Apply the same gate.
Require contiguous visible bars through 15:15 so the paired screen
can identify the first crossing. This is a retrospective comparison.

| Window | Eligible sessions | Signals | Fills | Net after costs | Net per fill | Control net per fill |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exploration | 329 | 103 | 101 | −$10.69 | −$0.1058 | −$0.1224 |
| Validation | 83 | 28 | 28 | −$2.92 | −$0.1043 | −$0.1215 |

The extended observation window produced signals in validation. The
candidate lost less per fill than the control in both windows, but net
remained negative and the rule failed the gate. Neither arm had an
unresolved exit.

Reproduce with `uv run python data/v1-final-hour-first-breakout/screen.py`.

## Paired execution attribution

Use dates on which both the first-breakout rule and the unconditional
15:00 control filled. Keep the original fills. Decompose each net
result into the decision-to-15:55 close move and the difference
between that reference and modeled net. Compare both arms on those
dates to describe the joint effect of signal timing and fill pricing.

| Window | Dates with both fills | Breakout gross | Breakout execution difference | Breakout net | 15:00 gross | 15:00 execution difference | 15:00 net |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Exploration | 93 | +0.0567 | −10.2873 | −10.2306 | +3.3314 | −10.2920 | −6.9606 |
| Validation | 25 | −0.1400 | −2.7424 | −2.8824 | +1.2142 | −2.7566 | −1.5424 |

Dollars are sums across one-share fills. On the shared fill dates,
the breakout trailed the earlier entry both before and after modeled
execution. The paired sample is defined by fills and therefore answers
a different question from the full-window comparison.

Reproduce with `uv run python data/v1-final-hour-first-breakout/paired.py`.
The script reconciles all outcomes to the original replay.
