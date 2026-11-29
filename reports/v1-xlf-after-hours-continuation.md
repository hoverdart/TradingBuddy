# XLF continuation after an after-hours advance

Test whether XLF rising during the first 30 minutes after a full
regular session predicts next-session continuation. Compare the
previous regular close with the last positive-volume raw SIP bar
ending 26–30 minutes after that close. Require both marks and
compare strictly higher closes with flat or lower closes. The
fixed five-minute observation window avoids requiring a trade in
the exact minute and does not fill missing prices.

Keep the original next-session XLF opportunity set and compare
fixed-clock 10:02–15:55 quotes with 2 bps added slippage per side.
Require positive net and a lead per date over the comparison in
both existing historical windows for further evaluation.

| Window | Usable / eligible dates | Quote-covered signals | Signal net +2 bps | Signal / control net per date |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 263/328 | 115 | −$0.37 | −$0.0032 / −$0.0688 |
| Validation | 68/82 | 29 | −$0.51 | −$0.0177 / −$0.0811 |

The stronger after-hours cohort lost less per date in both windows
but still had negative net. The existing resting-limit model also
lost money in both. The rule did not pass the gate.

Reproduce with `uv run python data/v1-xlf-after-hours-continuation/screen.py`.

## Later quote check

Apply the unchanged after-hours classification and quote benchmark
to September–November. Require the same prior full session and
completed observed marks. Report all cost assumptions.

| Later cohort | Quote dates | Displayed net | Net +2 bps | Net +5 bps | Net per date +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| After-hours advance | 22 | −$1.67 | −$2.17 | −$2.91 | −$0.0984 |
| Comparison | 15 | −$0.42 | −$0.76 | −$1.26 | −$0.0504 |

Thirty-seven of 40 base dates had a usable after-hours reference
and all had quote coverage. The relative advantage reversed in
the later window, and signal net was negative before added slippage.
Reproduce with `uv run python data/v1-xlf-after-hours-continuation/later.py`.

## Midpoint attribution

| Window | Signal midpoint net | Signal displayed net | Signal / control midpoint move per date |
| --- | ---: | ---: | ---: |
| Exploration | +$5.42 | +$1.97 | +$0.0471 / −$0.0184 |
| Validation | +$0.95 | +$0.08 | +$0.0328 / −$0.0306 |
| September–November | −$1.01 | −$1.67 | −$0.0459 / +$0.0020 |

Both sides of each archived SIP quote were reconstructed from
verified snapshots. Displayed net reconciled to the stored quote
benchmark. The later signal lost money before spread and fees, so
the reversal also appears at the midpoint reference.

Reproduce with `uv run python data/v1-xlf-after-hours-continuation/midpoint.py`.

## After-hours move as a model input

Add the prior regular close to after-hours mark fractional change
to the original quote-target ridge model. Use the same observed
mark and prior full-session rule as the binary replay. Fit an
otherwise identical baseline on common dates. Use the original
positive forecast threshold and 2 and 5 bps evaluation gate.

| Window | Augmented signals | Augmented net +2 bps | Augmented net +5 bps | Matched baseline net +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Validation | 25/65 | +$0.65 | −$0.11 | +$0.57 |
| September–November | 14/37 | −$2.88 | −$3.36 | −$2.74 |

Both models used 257 training examples and the same evaluation
quotes. The incremental validation gain was small and did not
survive the 5 bps stress. The later absolute net remained
negative and the model failed the gate.

Reproduce with `uv run python data/v1-xlf-after-hours-continuation/quote_target.py`.

## Coverage and refit attribution

| Fit and date set | Validation net at +2 bps (signals) | September–November net at +2 bps (signals) |
| --- | ---: | ---: |
| Original on all covered dates | −$1.77 (31) | −$2.58 (14) |
| Original scored only on after-hours-covered dates | −$1.61 (26) | −$2.74 (12) |
| Original features refit on common training dates | +$0.57 (24) | −$2.74 (11) |
| After-hours feature on the matched fit | +$0.65 (25) | −$2.88 (14) |

All common outcomes reconciled. Restricting evaluation coverage
alone did not turn the validation net positive. Refitting on the
smaller training sample accounted for about $2.18 of improvement
on the common validation dates. The feature added only $0.08.

## Joint overnight features

Add both the prior close-to-16:30 move and the 09:00-to-09:29
premarket move, using their existing observed-mark rules.
Use identical training and evaluation rows for a ten-feature
control. Keep the ridge penalty, target and zero threshold fixed.
Require positive net and an advantage over the unconditional
benchmark in both evaluation periods at 2 and 5 bps.

| Window | Joint signals | Joint net +2 bps | Joint net +5 bps | Matched baseline net +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Validation | 22/58 | −$1.70 | −$2.37 | −$0.78 |
| September–November | 12/32 | −$1.82 | −$2.24 | −$1.42 |

Both models used 210 training examples and identical evaluation
outcomes. The overnight inputs worsened both aggregate results
and failed the original profitability and comparison gates.

Reproduce with
`uv run python data/v1-xlf-after-hours-continuation/joint_quote_target.py`.
