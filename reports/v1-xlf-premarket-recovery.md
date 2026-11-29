# XLF recovery before the open

Test whether an early premarket dip followed by a recovery identifies
profitable continuation later in the session. Require the completed
09:00 ET XLF close below the exact previous regular-session close.
Within that cohort, compare dates where the 09:29 close recovers
above the 09:00 price against dates where it does not. Require
exact usable bars with positive volume and no interpolation.
The classification is known before 09:30, with no regular-session
price required for the signal.

Keep the existing XLF 10:00 resting opportunity set, and evaluate
the same 10:02–15:55 quote benchmark at 2 bps additional slippage
per side. Require positive net and higher net per date than the
control in both reviewed windows for further study.

The approved replay snapshots have no premarket bars. Collect separate
raw SIP context restricted to the same window bounds, keeping the
approved regular closes and quote outcomes. Require the exact same
premarket marks and retain the original classification.

| Window | Usable premarket marks / base dates | Recovery quote dates | Recovery quote net +2 bps | Net per date, recovery / control |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 90/328 | 21 | +$1.81 | +$0.0864 / −$0.0745 |
| Validation | 25/82 | 3 | +$0.30 | +$0.0998 / +$0.1774 |

The resting replay gained $0.51 across 21 exploration fills and $0.14
across three validation fills. The quote result was positive in both
windows but trailed the validation comparison per date. Exact premarket
coverage was sparse and the validation result rests on three signals.
The rule failed the comparison gate.

Reproduce the coverage and replay with `screen.py` and `extended.py`
under `data/v1-xlf-premarket-recovery/`.

## Later quote replay

Apply the same premarket rule on the existing September–November
raw SIP archive. Preserve the original regular-session opportunity
eligibility and exact marks. Evaluate the same fixed-clock ask/bid
quote outcomes with no extra slippage and with 2 and 5 bps per side.
Do not widen the premarket window to increase coverage.

Seven of 40 base dates had both exact premarket marks. Four were
below the prior close at 09:00, and none recovered by 09:29.
The four control dates had a combined quote net of −$0.34 at
2 bps. The later archive had no candidate signal to replicate.
The original comparison failure and sparse coverage leave the
rule outside the forward evaluation.

Reproduce with `uv run python data/v1-xlf-premarket-recovery/later.py`.

## Five-minute observed-mark replay

The exact-mark coverage check motivated a fixed alternative.
At each premarket cutoff, use the latest positive-volume
completed bar ending within the preceding five minutes.
Use only an actual bar visible by the cutoff. The windows
do not overlap. Keep the previous regular close, signal
comparison, resting order and quote costs fixed. Require the
same performance gate in both original windows.

| Window | Usable premarket marks / base dates | Recovery quote dates | Recovery quote net +2 bps | Net per date, recovery / control |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 263/328 | 50 | −$0.50 | −$0.0100 / −$0.0189 |
| Validation | 73/82 | 14 | −$0.51 | −$0.0367 / −$0.0369 |

Every exact-mark opportunity retained its original classification
and outcome. The additional observations removed the positive
absolute results in both windows. The bar replay also remained
negative at −$3.93 and −$1.55. This variant failed its gate.

Reproduce with `uv run python data/v1-xlf-premarket-recovery/five_minute.py`.

## Five-minute marks in the later archive

Repeat the September–November comparison with the same fixed
five-minute observed-mark rule. Preserve all other conditions.
Reconcile any shared exact-mark outcomes.

Coverage rose from seven to 35 of 40 base dates. The later screen
found two recovery dates and ten controls. At 2 bps the recovery
total was +$0.0063, or +$0.0032 per date, versus +$0.0486 per
control date. At 5 bps the recovery total fell to −$0.0592.
All four exact-mark control outcomes reconciled. More coverage
did not produce evidence of a useful later advantage.

Reproduce with `uv run python data/v1-xlf-premarket-recovery/later_five_minute.py`.

## Premarket move as a model input

Use the five-minute observed marks to compute the 09:00-to-09:29
fractional price change as one continuous input to the original
quote-trained model. Retain the same target, ridge penalty, and
zero decision threshold. Fit a ten-feature control on the exact
same quote-covered rows. Require positive net and a lead over
the unconditional benchmark at 2 and 5 bps in validation and
September–November. Do not use the binary recovery condition.

| Window | Premarket model signals | Net +2 bps | Net +5 bps | Matched baseline net +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Validation | 28/69 | −$0.65 | −$1.50 | −$1.65 |
| September–November | 12/35 | −$1.25 | −$1.66 | −$1.26 |

Both fits used 257 training examples and identical evaluation
dates and outcomes. The feature reduced the validation loss, but
both later totals were about the same and the added feature lost
more per selected date. The augmented model failed the gate.

Reproduce with `uv run python data/v1-xlf-premarket-recovery/quote_target.py`.

## Premarket VWAP reclaim

Test a separate premarket comparison using the same SIP archives and
resting and quote benchmarks. Require the 09:00 reference below the
prior regular close. At 09:29 the latest usable close must be above
the volume-weighted typical price from bars ending after 09:00 and
before that latest bar. Require a
nonempty premarket reference and the existing five-minute mark
coverage. The comparison uses the other eligible gap-down dates.
Require positive quote net and higher net per date at 2 bps in
both existing research windows.

| Window | Quote-covered signals | Quote net +2 bps | Net per date, signal / comparison | Resting net |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 59 | −$6.90 | −$0.1169 / +$0.1009 | −$11.93 |
| Validation | 21 | −$1.64 | −$0.0780 / +$0.0296 | −$3.12 |

The reclaim rule lost money and trailed the comparison in both windows.
The weighted reference used only observed bars, and it excluded the bar
used to test the reclaim. Reproduce with
`uv run python data/v1-xlf-premarket-recovery/premarket_vwap.py`.

## Signal overlap

On dates with both premarket classifications and a usable 250 ms
execution quote pair, group the unchanged signals by agreement.
Report net at 2 bps for every group. This is descriptive and
does not register a new rule based on the groups.

| Signal group | Exploration net (dates) | Validation net (dates) |
| --- | ---: | ---: |
| Both rules | −$4.52 (42) | −$0.25 (11) |
| Recovery only | +$4.02 (8) | −$0.26 (3) |
| VWAP only | −$2.38 (17) | −$1.39 (10) |
| Neither | +$1.23 (44) | +$0.65 (10) |

The two replays had identical quote coverage and outcomes. Their
shared selections lost money in both windows. The positive
recovery-only result in exploration reversed in validation.

### Coverage and refit attribution

| Fit and date set | Validation net at +2 bps (signals) | September–November net at +2 bps (signals) |
| --- | ---: | ---: |
| Original, all covered dates | −$1.77 (31) | −$2.58 (14) |
| Original, common dates | −$1.65 (29) | −$1.26 (13) |
| Original features refit on common training dates | −$1.65 (29) | −$1.26 (13) |
| Premarket feature on the matched fit | −$0.65 (28) | −$1.25 (12) |

The restricted baseline kept the same entry count and net before
and after refitting in both windows. The added feature improved
the validation total by $1.00 and the later total by less than
one cent. The apparent improvement from the full later baseline
came almost entirely from removing dates without premarket coverage.
Common quote outcomes reconciled across all three fits.
