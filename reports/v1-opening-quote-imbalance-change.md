# Change in opening quote imbalance

Test whether a rising displayed bid-size share before 10:00 ET is
associated with a profitable XLF entry. Keep the pre-existing ten
strict one-second snapshots and compare the mean normalized size
imbalance of the last five with the first five. A strictly positive
change triggers a signal. Compare against other usable windows.
Use the existing 250 ms feature delay and report the registered
1,000 ms delay as a sensitivity.

Evaluate the original resting one-share outcome and the independent
displayed 10:02 ask to 15:55 bid benchmark. Require positive net and
a lead per eligible date in both windows for further testing.
Historical quote event times do not establish actual receipt.

| Feature delay | Window | Signal quote dates | Signal displayed net | Control displayed net (dates) | Signal resting net | Displayed net +5 bps per side |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 250 ms | Exploration | 80 | +$2.78 | −$6.41 (88) | −$10.64 | −$1.30 |
| 250 ms | Validation | 17 | +$0.76 | −$1.63 (21) | −$1.30 | −$0.12 |
| 1,000 ms | Exploration | 70 | +$0.69 | −$5.21 (80) | −$11.28 | −$2.86 |
| 1,000 ms | Validation | 14 | −$1.97 | +$1.11 (24) | −$3.70 | −$2.69 |

At 250 ms, the signal beat controls and net was positive at displayed
prices. It remained positive at 2 bps per side (+$1.15 and +$0.41),
but failed with 5 bps and under the resting replay. Restricting both
delay scenarios to the same 28 quote-covered validation dates left
+$0.75 on 14 signals at 250 ms and −$1.11 on 10 signals at 1,000 ms.
The delay sensitivity persists on common coverage. The two delay
scenarios use the same 250 ms execution marks so only feature timing
changes. No candidate advances on this evidence.

Reproduce the headline screen with
`uv run python data/quarantine/opening-quote-feature-coverage/imbalance_change.py`.
The cost stresses use the existing full-calendar quote comparison.

## Cost and week concentration

Keep the 250 ms feature and its quote-covered positive signals.
Measure how much additional symmetric slippage consumes the displayed
net. Since stressed sell fees may round, report the break-even
crossing to the nearest tenth of a basis point using the observed
two- and five-basis-point scenarios as endpoints for a linear
approximation. Separately omit each ISO week from the zero- and
two-basis-point quote nets, preserving the fixed signal dates.

| Window | Approximate break-even added slippage per side | Weeks with signals | Positive after excluding one week, displayed | Positive after excluding one week, 2 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 3.4 bps | 53 | 52/53 | 51/53 |
| Validation | 4.3 bps | 14 | 13/14 | 12/14 |

At 2 bps, the least favorable week omission changed exploration
net to −$2.90 and validation net to −$0.49. Even without added
slippage, omitting one week in each window was enough to erase its
gain. These are fixed-sample sensitivities. No parameters changed.

Reproduce with `uv run python data/quarantine/opening-quote-feature-coverage/imbalance_change_robustness.py`.

## Same-week comparison at two basis points

Retain weeks with both positive and nonpositive quote-covered
features at 250 ms. Use the fixed two-basis-point quote outcome.
Compare the observed signal total with random selections that
retain the number of signals observed in each week. Draw 20,000
samples with a fixed seed. This is a descriptive comparison on an
already examined sample. It does not account for earlier trials
or prove that days are exchangeable within weeks.

| Window | Mixed weeks | Matched signal dates | Signal net | Matched control net | Random selections matching or exceeding signal |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 38 | 58 | +$3.73 | −$7.81 | 139/20,000 (0.7%) |
| Validation | 10 | 11 | +$0.86 | −$0.80 | 2,718/20,000 (13.6%) |

The signal remained positive on the matched dates, but the validation
result was less unusual under its within-week comparison. These
figures concern displayed quotes and leave the slower-feature
and stricter-cost failures in place.

Reproduce with
`uv run python data/quarantine/opening-quote-feature-coverage/imbalance_change_weekly.py`.

## Later historical replication protocol

Collect the pre-decision minute for every full session in the existing
September 30–November 27 research archive based solely on the exchange
schedule, before applying the signal. Use only XLF SIP quotes. Apply
both original feature delays and join to the existing 250 ms entry
and exit quote benchmark. Report displayed and stressed totals, with
the same control. This is a previously examined historical period
for other strategies and does not change the forward registration.

All 41 full-session pre-decision snapshots verified, with 83,479
valid unique timestamps. For comparability with the original label
screen, use the later opening model's scored-date set when joining
the fixed-clock quote outcomes.

| Feature delay | Signal quote dates | Displayed net | Net +2 bps | Net +5 bps | Displayed control net (dates) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 250 ms | 17 | −$0.43 | −$0.81 | −$1.37 | −$0.34 (17) |
| 1,000 ms | 7 | +$0.81 | +$0.66 | +$0.42 | −$1.26 (20) |

The predeclared primary delay failed even at displayed quotes.
The longer delay went positive on seven dates after losing money
in the original validation window. Changing the delay now would
select on later performance, so neither setup advances.

Reproduce with `evaluate.py` under
`data/quarantine/opening-imbalance-change-later/`.

## Delay agreement check

Restrict to quote-covered dates with usable features at both original
delays. A signal requires a positive imbalance change at both delays.
Compare with all other common-coverage dates. Keep the execution
quotes and cost scenarios fixed. This tests agreement across
observation delays on already examined windows.

| Window | Common dates | Agreement signals | Signal displayed net | Signal net +2 bps | Signal net +5 bps | Control displayed net |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exploration | 116 | 45 | +$1.84 | +$0.93 | −$0.44 | −$5.64 |
| Validation | 28 | 10 | −$1.11 | −$1.31 | −$1.62 | +$0.56 |
| Later historical | 26 | 6 | +$0.51 | +$0.38 | +$0.18 | −$0.51 |

Requiring agreement did not resolve the validation loss. The result
uses identical execution marks for the two feature delays on every
common date. The agreement rule does not advance.

Reproduce with
`uv run python data/quarantine/opening-imbalance-change-later/agreement.py`.

## Two-minute price response

Keep the existing 10:00 imbalance-change timestamps and both feature
delays. Measure the XLF close-to-close move from 10:00 to 10:02 for
the same historical signal and control dates. Require both completed
bars. This measures the immediate price response and does not assume
a fill at the decision close. Report both delays without retuning.

| Window | Feature delay | Signal dates | Signal mean XLF move | Control mean XLF move |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 250 ms | 84 | +$0.00676 | −$0.01720 |
| Validation | 250 ms | 17 | −$0.01341 | +$0.00780 |
| Later | 250 ms | 17 | −$0.01088 | +$0.01441 |
| Exploration | 1,000 ms | 72 | −$0.00258 | −$0.00402 |
| Validation | 1,000 ms | 15 | −$0.01120 | −$0.00940 |
| Later | 1,000 ms | 7 | −$0.05571 | +$0.02925 |

Both bars were visible at their respective reference times on
every scored date. The 250 ms signal led in exploration and
trailed in both evaluation windows even at the untradeable close
references. No two-minute strategy advances on this evidence.

Reproduce with
`uv run python data/quarantine/opening-imbalance-change-later/two_minute_response.py`.
