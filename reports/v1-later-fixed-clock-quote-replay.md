# Later fixed-clock XLF quote benchmark

Register before collection. On all full sessions in the existing
September 30–November 27, 2026 calendar-selected research window,
use the same 10:02 and 15:55 SIP quote requests and post-mark
250 ms primary and one-second secondary delay. Preserve quote
validity and 750 ms maximum wait. Apply the two frozen model
signals from their existing later replays. Report signal and
non-signal net per date, paired quote coverage, and the existing
0, 2, and 5 bps additional slippage scenarios. Use the 5 bps
scenario for comparison against uniformly drawn dates matching
each model's weekly frequency. This is a displayed-price diagnostic
on previously examined dates. No reserved holdout or forward data.

The calendar contains 42 sessions. The shortened session was
excluded by the registered rule. All 82 quote snapshots verified,
and both delays yielded usable quotes on all 41 full sessions.
Forty dates also had frozen predictions.

| Model, 250 ms | Signal dates | Displayed net | +2 bps per side | +5 bps per side | Matched schedules at least as good |
|---|---:|---:|---:|---:|---:|
| Combined | 7 | +$0.53 | +$0.37 | +$0.13 | 31.54% |
| Signed volume | 6 | +$0.19 | +$0.05 | −$0.15 | 41.37% |

The primary stressed matched expectations were −$0.49 and −$0.50.
The respective central 95% intervals were −$2.82 to +$1.41 and
−$2.78 to +$1.45. The one-second quote result was similar.
Neither beat the matched schedules by the same margin seen
in exploration. These fixed-clock results measure a different
entry and exit path from the registered resting-order replay.

Reproduce with `post_mark.py --later` and `later_scores.py` under
`data/quarantine/opening-calendar-quote-execution/`.

Both models shared six signal dates. The combined model's extra
November 9 date contributed +$0.28 under the primary stressed
benchmark, accounting for the gap in reported net.

## Paired resting versus fixed-clock attribution

Register before computing. On closed resting trades with fixed-clock
quotes, reproduce the original multi-share net, then recompute it
for one share with the same recorded entry cap and exit. Decompose
the 5 bps fixed-clock quote net difference into entry price, exit
timing under the adverse-bar sale rule, scheduled exit price basis,
and fees. Report the expired entry separately. This isolates
historical pricing and timing differences without replaying risk.

All six shared closes reproduced their original portfolio nets.
On the same dates and one share each, the resting replay earned
$0.695 and the stressed fixed-clock benchmark lost $0.153. Exit
timing accounted for $0.844 of the $0.847 difference. Entry price
and scheduled exit price basis together accounted for less than
one cent, and fees matched. The fixed-clock benchmark's $0.282
November 9 gain was on an expired resting attempt, outside the
matched six dates.

Reproduce with
`uv run --no-sync python data/quarantine/opening-calendar-quote-execution/later_attribution.py`.

## Exploration and validation attribution

Register before computing. Apply the same one-share accounting
and pricing decomposition on the two approved splits. Use only
model closes with the matching 250 ms displayed quote pair and
report unmatched dates. This checks whether exit timing contributes
in the same direction across examined windows.

| Window and model | Resting net, one share | Fixed-clock net | Fixed-clock minus resting from exit timing |
|---|---:|---:|---:|
| Exploration, combined | +$0.50 | +$5.54 | +$4.78 |
| Exploration, signed volume | +$0.88 | +$5.73 | +$4.78 |
| Validation, one shared close | +$0.44 | +$0.51 | $0.00 |
| Later, six shared closes | +$0.69 | −$0.15 | −$0.84 |

All approved-split resting closes had matched quotes and original
portfolio amounts reconciled. Holding to the scheduled sale
helped in exploration, made no timing difference in validation,
and hurt in the later window. That variability leaves the
advantage of either exit timing unconfirmed.

Reproduce with the same attribution command and
`--split exploration` or `--split validation`.

## Downside exposure on matched entries

Register before computing. On the matched historical closes, hold
recorded entry time, cap and size fixed. Compare the worst adverse
bar sale between the first full minute after entry and the actual
exit with the same measure through 15:55. Include the exit bar and
sell fees. Skip an incomplete or unavailable path. The worst bar
is an exposure benchmark and does not trigger a simulated
liquidation. Compare against the original $2 planned-loss budget
as a reference for scale.

| Matched set | Worst while held to registered exit | Worst while held to 15:55 | Trades beyond $2, registered / hold |
|---|---:|---:|---:|
| Exploration, both models' worst | −$1.73 | −$1.92 | 0 / 0 |
| Validation, shared | −$0.78 | −$0.78 | 0 / 0 |
| Later, six shared | −$2.23 | −$5.91 | 1 / 2 |

No paired path was incomplete. The stop limited the worst later
exposure without guaranteeing the planned $2 loss budget. The
comparison excludes the entry minute because the order of the
entry and the bar low cannot be known from that bar. Reproduce
with `exposure.py --split exploration`, `--split validation`,
or `--split later` in the quote research directory.
