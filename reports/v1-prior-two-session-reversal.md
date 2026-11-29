# XLF reversal after two prior down sessions

Register before computing. At the existing 10:00 ET decision, buy XLF
if each of the two immediately preceding sessions closed below its own
previous session's close. Compare with the remaining eligible sessions.
Use three adjacent exchange closes known before entry. Reset eligibility
across a missing or unavailable close and at each split boundary.

Reuse the examined Phase 2 one-share resting entry and 15:55 ET exit
from the market-gap screen, with its existing eligibility, cap, and costs.
Require positive net and better net per fill than the comparison group in
both splits before portfolio replay. Use only approved XLF bars and saved
research traces.

| Split | Candidate fills | Candidate net | Candidate net per fill | Control net per fill |
|---|---:|---:|---:|---:|
| Exploration | 63 | −$5.87 | −$0.0932 | −$0.1289 |
| Validation | 20 | −$1.49 | −$0.0745 | −$0.1642 |

Two source dates in each split lacked the required preceding closes at
the split boundary. Among the eligible dates, the rule improved net per
fill by $0.0358 and $0.0897, respectively. It lost money in both splits
under the existing fills and costs, so it failed the portfolio-replay gate.

Reproduce with
`uv run --no-sync python data/v1-prior-two-session-reversal/screen.py`.

## Fixed-fill attribution

Register before running. On the exact filled dates, compare the
close of each modeled entry minute with the close of the scheduled
exit minute. Reconstruct the registered net to reconcile the saved
trace. Decompose benchmark-minus-net into the entry cap premium
relative to the entry-minute close, exit adverse pricing and modeled
spread/slippage, and fees. This is a price benchmark on already filled
dates. It changes neither fills nor rules.

| Candidate split | Entry-to-exit close move | Entry premium | Exit drag | Fees | Modeled net |
|---|---:|---:|---:|---:|---:|
| Exploration | +$2.16 | $3.60 | $3.16 | $1.26 | −$5.87 |
| Validation | +$0.94 | $1.09 | $0.95 | $0.40 | −$1.49 |

The comparison trades' close moves summed to −$1.03 and −$2.33,
respectively. On the candidate's fixed fills, the total gap between
benchmark and modeled net would have to fall by approximately 73%
in exploration and 61% in validation to break even. The entry premium
alone exceeded the close move in both. A lower entry price can change
which orders fill, so this accounting exercise gives no estimate of
the performance of a lower cap.

Reproduce with
`uv run --no-sync python data/v1-prior-two-session-reversal/attribution.py`.

## Decision-mark cap replay

Register before replay. Apply the existing decision-mark cap convention
to the fixed two-down-session signal and its comparison group. Round
the 10:00 close down to the cent. Hold the original resting window,
trade-through rule, costs, and scheduled exit fixed. Reproduce original
fills and nets first. Require positive net and better net per fill than
the corresponding at-mark comparison group in both examined splits
before portfolio replay.

| Split | Original net (fills) | At-mark net (fills) | At-mark control net per fill |
|---|---:|---:|---:|
| Exploration | −$5.87 (63) | −$3.63 (53) | −$0.1149 |
| Validation | −$1.49 (20) | −$0.81 (18) | −$0.1265 |

All original fill statuses, timestamps, and net amounts reproduced
exactly. The lower cap removed 12 fills, which had earned a combined
$0.48 under the original cap. It delayed 32 of the 71 retained fills.
The altered rule improved net and still beat the control per fill,
but failed the positive-net gate in both examined splits.

Reproduce with
`uv run --no-sync python data/v1-prior-two-session-reversal/at_mark.py`.

## SPY-based signal

Register before computing. Replace the three XLF session closes in
the signal with the three corresponding SPY closes. Keep the XLF
trade and the exact opportunity records from the earlier replay.
Report the original cap as primary and the already examined
decision-mark cap as a sensitivity. Apply the same positive-net
and better-than-control per-fill requirements in both splits to
the primary result.

| Split | Original cap net (fills) | Decision-mark net (fills) |
|---|---:|---:|
| Exploration | −$4.78 (55) | −$2.63 (44) |
| Validation | −$2.53 (17) | −$1.86 (16) |

The SPY rule shared 34 of its 58 exploration signals and 6 of its
17 validation signals with the XLF rule. The SPY-based candidate
lost money under both caps in both splits. It also underperformed
the comparison per fill in validation under both caps. It failed the
primary screen.

Reproduce with
`uv run --no-sync python data/v1-prior-two-session-reversal/spy_signal.py`.

## Earlier chronological replication

Register before examining the result. Apply the original XLF rule and
cap to the full earlier Phase 2 research expansion of September 2022
through September 2024. Use the inherited full-session entry and exit
bar eligibility and prior SPY open/close context. Use the original
exploration spread assumption, 5 bps per-side slippage and sell fees.
Report net and net per fill against the same complement. Require
positive net and an advantage per fill to pass this replication.

Of 494 eligible sessions, 111 triggered the rule and 108 filled.
The rule lost $11.86, or $0.110 per fill. The comparison lost
$29.01 across 360 fills, or $0.081 per fill. The rule failed both
criteria. Its relative advantage in the two more recent examined
splits did not carry over to this earlier period.

Reproduce with
`uv run --no-sync python data/v1-prior-two-session-reversal/earlier.py`.
