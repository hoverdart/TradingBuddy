# Earlier calendar quote training sample

Collect the fixed-clock XLF execution quote benchmark for every full
session in the existing September 2022–September 2024 raw SIP research
reservation. Choose dates only from the exchange calendar and reuse
verified historical quote windows already archived at the required
timestamps. Require the original 250 ms and one-second quote rules.
The original holdout and registered forward archive are outside scope.

Fit the existing ten opening features using only the resulting earlier
2 bps quote labels. Compare with unconditional entries at 2 and 5 bps
in the unchanged exploration, validation and September–November quote
windows. Keep the same ridge penalty, strictly positive threshold, and
require positive net and an advantage per entry in all three evaluation
windows. The later archives were already examined for other hypotheses.

## Results

The collection verified both endpoint snapshots on all 497 full
sessions. There were 474 usable quote pairs at 250 ms and 469 at
one second. Complete opening features left 472 training examples.
The validation and later quote outcomes reconciled exactly with
the prior quote model benchmark.

| Evaluation window | Signals / covered | Net +2 bps | Net +5 bps | Net per signal / unconditional +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 41/319 | +$5.30 | +$4.06 | +$0.1292 / −$0.0386 |
| Validation | 15/78 | +$0.22 | −$0.23 | +$0.0150 / −$0.0605 |
| September–November | 12/40 | −$0.46 | −$0.87 | −$0.0386 / −$0.0682 |

The fit beat the unconditional comparison per signal in each
window but did not meet the absolute profitability gate. It
failed at 5 bps in validation and at both costs in September–November.
The fit is not registered for forward evaluation.

Reproduce with `collect.py` and `fit.py` under
`data/quarantine/earlier-calendar-quote-target/`.

## Displayed prices and week concentration

Keep the saved positive predictions and the same dates. Measure
net at displayed prices before added slippage, then drop one ISO
week at a time from the 2 bps results. No fit or threshold changes.

| Window | Displayed net | Signal weeks | Remaining 2 bps net range | Positive omissions |
| --- | ---: | ---: | ---: | ---: |
| Exploration | +$6.12 | 28 | +$0.34 to +$6.23 | 28/28 |
| Validation | +$0.53 | 9 | −$0.63 to +$1.00 | 7/9 |
| September–November | −$0.19 | 6 | −$1.24 to +$1.09 | 1/6 |

The exploration gain survived each one-week omission. The small
validation gain failed two omissions, and September–November
lost money even before added slippage.

Reproduce with `robustness.py` in the experiment directory.

## Pooled chronological fit

Fit the same ten-feature model on the union of earlier and exploration
examples. Freeze scaling, penalty and decision threshold as before.
Evaluate only the subsequent validation and September–November
quotes. Require positive net and a lead per entry at both costs.

| Window | Signals / covered | Net +2 bps | Net +5 bps | Net per signal / unconditional +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Validation | 18/78 | +$0.75 | +$0.20 | +$0.0419 / −$0.0605 |
| September–November | 12/40 | −$1.81 | −$2.22 | −$0.1511 / −$0.0682 |

The fit used 791 chronological training examples. The source
checksums and evaluation outcomes matched the earlier-only
run. Pooling improved validation, but it worsened the later result
and failed the gate. Reproduce with `pooled.py` in the experiment
directory.

## Paired signal overlap at 2 bps

| Window | Both fits | Earlier-only fit | Pooled fit only | Neither |
| --- | ---: | ---: | ---: | ---: |
| Validation | +$0.44 (12) | −$0.21 (3) | +$0.32 (6) | −$5.26 (57) |
| September–November | −$0.17 (10) | −$0.30 (2) | −$1.65 (2) | −$0.62 (26) |

Every date and quote outcome reconciled. Pooling changed only two
selections in each direction in the later period, yet the two new
selections contributed $1.65 of losses. This distinguishes changes
in trade selection from changes in frequency or execution.

## Robust earlier-only fit

Use the same 472 earlier outcomes and the existing Huber recipe.
Set its transition from the earlier-only ridge residuals using the
previously fixed 1.345 times the normal-consistent median absolute
deviation. Keep the feature scaling, penalty, signals and evaluation
gate unchanged.

The fit converged in 23 iterations at a training transition of
$0.2663. Its source bindings and evaluation outcomes matched the
earlier-only ridge run.

| Window | Signals / covered | Net +2 bps | Net +5 bps | Net per signal / unconditional +5 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 38/319 | +$3.78 | +$2.61 | +$0.0688 / −$0.0692 |
| Validation | 3/78 | +$1.29 | +$1.20 | +$0.3991 / −$0.0912 |
| September–November | 8/40 | +$0.39 | +$0.11 | +$0.0142 / −$0.1019 |

The model met the historical quote screen at both costs in all
three windows. Its evidence is sparse. At 5 bps, removing a single
signal week left a positive result in 27/28 exploration omissions,
3/3 validation omissions, and 2/4 later omissions. The worst later
omission left a $0.79 loss. These are displayed-price benchmarks
from previously examined windows. The fit merits separate
forward research, with the registered models unchanged.

Reproduce with `huber.py` in the experiment directory.

On December 1, a training-only rebuild used the frozen fit's hashes
to verify both historical bar snapshots and the original quote-label
archive before fitting. It rebuilt all ten coefficients, the intercept,
feature scaling and Huber transition exactly in 23 iterations from
472 examples. The command reports the match without opening any
evaluation windows or publishing a new fit.

```sh
uv run --no-sync python scripts/rebuild_huber_fit.py
```

## Overlap with the existing frozen models

Compare the Huber model with the combined, SPY-only, and
signed-volume scores on common validation and later quote dates.
Keep all saved decision thresholds. Count Huber selections unique
against the union of the three and report their 5 bps quote net.
This comparison uses signal dates, not modeled resting fills.

| Window | Dates in common | Shared Huber and other signals | Huber-only signals | Other-model-only signals |
| --- | ---: | ---: | ---: | ---: |
| Validation | 78 | 1, +$0.51 | 2, +$0.69 | 0 |
| September–November | 40 | 6, +$0.39 | 2, −$0.27 | 2, −$0.45 |

The Huber fit supplies two additional historical signal dates
in each window. Its unique selections gained in validation and
lost in the later window. Count them separately when interpreting
incremental forward evidence. The registered gate is unchanged.

Reproduce with `frozen_overlap.py` in the experiment directory.

## Resting entry and protective exit

Apply the frozen positive Huber score to the original one-share
resting-entry and protective-exit replay. Intersect its dates with the
fixed-clock quote benchmark and compare both paths on that same sample.
Use zero for missed orders and skipped sessions. Report fills and net
alongside cash and an unconditional attempt on every eligible date.
Reuse the original resting-order cap, cost, and exit assumptions.

| Window | Eligible dates | Huber attempts / fills | Huber resting net | Huber resting net per eligible date | Unconditional fills | Unconditional resting net | Unconditional resting net per eligible date | Huber fixed-clock net at 5 bps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Exploration | 319 | 38 / 37 | −$2.7658 | −$0.008670 | 306 | −$37.8222 | −$0.118565 | +$2.6136 |
| Validation | 78 | 3 / 3 | +$0.9335 | +$0.011967 | 77 | −$10.2175 | −$0.130993 | +$1.1974 |
| September–November | 40 | 8 / 7 | +$0.6411 | +$0.016027 | 39 | −$2.8727 | −$0.071818 | +$0.1135 |

Cash returned $0 in each window. Huber beat the unconditional
resting-order control in each window and fell below cash in exploration.
The same 38 selections gained under the fixed-clock path, so changing
the execution assumptions reversed the exploration result. The two
positive resting-order windows contained ten modeled fills combined.
The forward registration continues to measure the fixed-clock path.

Reproduce with `resting_overlap.py` in the experiment directory.

## Weekly comparison on equal calendar exposure

At 5 bps, aggregate both frozen Huber and unconditional quote
outcomes over each exchange week in the common sample. Huber
contributes zero on skipped dates. Include weeks with no signals
and use the same dates for both paths. Compare their weekly net,
count ties separately, and compare Huber with cash across signal
weeks. This is a descriptive comparison on previously examined dates.

| Window | All weeks ahead / tied / behind | Signal weeks ahead / tied / behind | Huber-positive signal weeks | Net advantage on signal weeks | Net advantage on weeks without signals |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 46 / 0 / 24 | 17 / 0 / 11 | 15/28 | +$7.0079 | +$17.6738 |
| Validation | 13 / 0 / 4 | 2 / 0 / 1 | 2/3 | −$0.0392 | +$8.3508 |
| September–November | 5 / 0 / 4 | 3 / 0 / 1 | 2/4 | +$4.1551 | +$0.0325 |

Nearly all of the later advantage came from weeks with signals,
while Huber produced positive net in only two of those four
weeks. The validation advantage came from weeks it sat out. This
decomposition leaves the registered forward comparison unchanged.

Reproduce with `weekly_control.py` in the experiment directory.

## Matched one-second quote delay

Keep the saved Huber forecasts and positive threshold. Compare
250 ms and 1,000 ms entry and exit marks only on dates usable
at both delays. Use the same one-share fee and additional
2 and 5 bps per-side costs. Compare cash and unconditional entry
at each delay. No model is fit on the delay results.

| Window | Matched dates / signals | Huber 2 bps, 250 / 1,000 ms | Huber 5 bps, 250 / 1,000 ms | Unconditional 5 bps, 250 / 1,000 ms |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 306 / 37 | +$3.5666 / +$3.4466 | +$2.4365 / +$2.3166 | −$21.2812 / −$21.5811 |
| Validation | 76 / 3 | +$1.2890 / +$1.2890 | +$1.1974 / +$1.1974 | −$6.8629 / −$6.8029 |
| September–November | 40 / 8 | +$0.3874 / +$0.3574 | +$0.1135 / +$0.0835 | −$4.0741 / −$4.0941 |

On these matched dates, the Huber result stayed above cash and
the unconditional comparison at both delays and costs. The later
5 bps result fell by $0.0300 to $0.0835 across eight one-share
signals. The forward registration still uses 250 ms.

Reproduce with `delay_overlap.py` in the experiment directory.

At one second, estimate the additional per-side cost needed to
reduce the 5 bps result to zero from the change between the 2 and
5 bps stresses. The estimated margins were 6.15 bps in
exploration, 39.24 bps in validation, and 0.92 bps in
September–November. For the later window, recomputing from the
stored bid and ask with the original fee formula at 6 bps per
side confirmed a $0.0078 loss over the eight signals. The first
two margins are extrapolations from the quoted cost scenarios.

## Random dates at the same trading frequency

Use the saved 250 ms quote outcomes at 5 bps per side. In each
historical window, keep Huber's signal count in every ISO week.
Compare its net with 100,000 uniform random draws of the same
number of dates within each week, without replacement. Use a
fixed seed of 20261128. This measures relative selection on those
weeks, with the historical quote outcomes and costs held fixed.

| Window | Huber net | Random control expected net | Random schedules matching or beating Huber |
| --- | ---: | ---: | ---: |
| Exploration | +$2.6136 | −$0.9191 | 6.56% of sampled schedules |
| Validation | +$1.1974 | +$0.3092 | 3/64 (4.69%) |
| September–November | +$0.1135 | −$1.2346 | 165/1,500 (11.00%) |

All possible schedules were also enumerated in the two smaller
windows. The random control itself gained in validation, so the
weeks selected by Huber accounted for part of its result there.
The later comparison favored Huber, with 11% of matched schedules
doing as well or better. Since the model and these historical
windows have already been examined, these ranks are descriptive.
The frozen forward gate is unchanged.

Reproduce with `matched_random.py` in the experiment directory.

## Score ranking across eligible dates

Order the saved Huber forecasts within each window and divide
them into four equal-frequency groups, with any remainder
assigned to the final group. Report quote net per date at 5 bps
from the lowest to the highest scores. This is an ex-post
diagnostic of score ordering, with no threshold selection or
change to the frozen strategy.

| Window | Lowest quartile | Second | Third | Highest quartile |
| --- | ---: | ---: | ---: | ---: |
| Exploration | −$0.0825 | −$0.0716 | −$0.1231 | −$0.0020 |
| Validation | −$0.0119 | −$0.2504 | −$0.0751 | −$0.0335 |
| September–November | −$0.1417 | −$0.1126 | −$0.1042 | −$0.0489 |

Only September–November showed a monotonic ranking. The highest
quartile was still negative in every window. It includes
negative-score dates that the frozen rule skips. The ranking
gives no historical support for taking the whole top quartile
to increase trade frequency.

Reproduce with `score_quartiles.py` in the experiment directory.

## Forecast magnitude

Compare Huber forecasts with the 2 bps quote outcomes used as
its training target. On all eligible dates, compare mean
absolute error with two constant forecasts, zero and the frozen
training intercept. On frozen positive-score dates, report
the forecast and realized means and mean absolute error. This
diagnostic assesses the forecast magnitude without changing
the selection threshold or translating scores into position sizes.

| Window | Huber MAE | Zero MAE | Intercept MAE | Selected mean forecast | Selected mean net | Selected MAE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exploration | $0.2654 | $0.2673 | $0.2666 | +$0.0242 | +$0.0994 | $0.3323 |
| Validation | $0.3093 | $0.3129 | $0.3088 | +$0.0148 | +$0.4297 | $0.4926 |
| September–November | $0.3536 | $0.3508 | $0.3537 | +$0.0414 | +$0.0484 | $0.5381 |

Huber had the lowest mean absolute error only in exploration.
In the later period its selected average forecast was close to
the realized average, while individual selected forecast errors
averaged $0.5381. Validation had only three selections. These
observations give weak support for using the dollar forecast to
size an individual position.

Reproduce with `magnitude.py` in the experiment directory.

## September 2020–September 2022 quote extension

Collect all full sessions in the September 30, 2020 through
September 29, 2022 raw SIP bar reservation. Use both original
fixed-clock XLF endpoints and both delay requirements. Keep
the resulting archive separate from the 2022–2024 training
sample. This calendar extension provides older quote labels
for a chronological replication. It does not alter the model
already registered for forward observation.

For the replication, fit the same Huber recipe on 2020–2022 only
using the existing 2 bps labels, feature scaling, penalty, and
robust transition rule. Evaluate the unchanged positive cutoff
first on 2022–2024 and then on the three previously examined
windows. Report all evaluation results, with positive net and a
higher mean than unconditional at both 2 and 5 bps required in
every window. This is research evidence from known eras.

Both endpoint snapshots verified for all 501 full sessions
(1,002 endpoint windows). There were 482 usable quote pairs
at 250 ms and 481 at one second. The older-only fit used
482 complete training examples. The original 2022–2024 fit
also reproduced its saved historical results exactly.

| Evaluation window | Signals / eligible | Net at 2 bps | Net at 5 bps | Mean per signal / unconditional at 5 bps |
| --- | ---: | ---: | ---: | ---: |
| September 2022–September 2024 | 36 / 472 | −$0.6710 | −$1.4525 | −$0.04035 / −$0.05650 |
| Exploration | 35 / 319 | +$1.6908 | +$0.6421 | +$0.01834 / −$0.06918 |
| Validation | 18 / 78 | −$1.2250 | −$1.7726 | −$0.09848 / −$0.09121 |
| September–November 2026 | 8 / 40 | −$1.0930 | −$1.3676 | −$0.17094 / −$0.10185 |

The older-only fit failed the historical gate. It was profitable
only in exploration and fell behind unconditional on mean per
signal in both validation and the latest window. Fitting the same
recipe to a different earlier era therefore did not reproduce
the later gains of the frozen candidate.

Use `collect.py --older` and `huber.py --older` in the experiment
directory to reproduce the extension.

## Pooled 2020–2024 Huber fit

Fit once on the union of the two disjoint training reservations,
using the same transition, penalty, and scaling recipe. Evaluate
the unchanged positive threshold on exploration, validation,
and September–November 2026 at both costs. Use the same
historical gate and retain the independently registered fit.

The pooled fit used 954 unique, chronologically ordered training
examples. It was profitable only in exploration.

| Evaluation window | Signals / eligible | Net at 2 bps | Net at 5 bps | Mean per signal / unconditional at 5 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 18 / 319 | +$0.8122 | +$0.2756 | +$0.01531 / −$0.06918 |
| Validation | 6 / 78 | −$0.5912 | −$0.7731 | −$0.12885 / −$0.09121 |
| September–November 2026 | 9 / 40 | −$0.8863 | −$1.1957 | −$0.13286 / −$0.10185 |

Adding the older era changed the selected dates and eliminated
the gains that the 2022–2024 fit showed in validation and the
latest window. The pooled fit failed the historical gate. Reproduce
with `huber.py --pooled-older` in the experiment directory.

### Which selections changed after pooling

Align the original and pooled forecasts on the same eligible
dates. Verify identical quoted outcomes, then report the counts
and 5 bps net for shared, original-only, and pooled-only positive
forecasts. Attribute the net difference to the two sets of
changed selections, with the benchmark and execution costs fixed.

| Window | Both fits | Original only | Pooled only | Pooled minus original |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 7, +$2.3064 | 31, +$0.3072 | 11, −$2.0308 | −$2.3380 |
| Validation | 0, $0.0000 | 3, +$1.1974 | 6, −$0.7731 | −$1.9705 |
| September–November | 5, +$0.8413 | 3, −$0.7278 | 4, −$2.0371 | −$1.3093 |

In the latest period, pooling removed three losing signals but
added four with larger combined losses. All five shared selections
contributed a combined gain. The validation selections had no
overlap, so the two fits' aggregate outcomes reflect entirely
different trade dates. Reproduce with `pooled_huber_overlap.py`.

## Pooled Huber fit without overnight gaps

Refit the 2020–2024 pooled model after removing the XLF and
SPY overnight-gap inputs. Keep both instruments' four opening
half-hour features, the original fit recipe, and the same
eligible dates so the result isolates the two feature removals.
Apply the positive threshold and the same three-window gate at
2 and 5 bps. Prior-close coverage remains part of eligibility.

| Evaluation window | Signals / eligible | Net at 2 bps | Net at 5 bps | Mean per signal / unconditional at 5 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 20 / 319 | +$1.3563 | +$0.7658 | +$0.03829 / −$0.06918 |
| Validation | 7 / 78 | −$0.3021 | −$0.5152 | −$0.07359 / −$0.09121 |
| September–November 2026 | 7 / 40 | −$0.7512 | −$0.9929 | −$0.14184 / −$0.10185 |

Removing the gaps improved total net in each window. The result
still lost money in validation and the latest period, and its
latest per-signal loss exceeded the unconditional control's.
It failed the historical gate. Reproduce with
`huber.py --pooled-older --no-gap`.

## Agreement across separate training eras

Test a candidate that selects a date only when the 2020–2022
fit and the 2022–2024 fit both forecast strictly positive net.
Keep their original fits and the common evaluation dates. Apply
the same historical cash and unconditional requirements at 2
and 5 bps. Report counts even if a window has no agreement.

| Window | Shared signals / eligible | Net at 2 bps | Net at 5 bps |
| --- | ---: | ---: | ---: |
| Exploration | 2 / 319 | +$3.2421 | +$3.1852 |
| Validation | 0 / 78 | $0.0000 | $0.0000 |
| September–November 2026 | 4 / 40 | +$0.8078 | +$0.6695 |

The two active windows beat cash and unconditional at both
costs, but validation reached neither a positive net nor a
per-selection comparison. Six signals across 437 dates leave
too little coverage here to establish a repeatable strategy.
The agreement rule failed the historical screen. Reproduce
with `era_agreement.py` in the experiment directory.

## Pooled training target normalized by entry price

Test whether changing XLF price levels distorted the pooled
dollar-denominated fit. Use the same 954 training examples and
divide each net 2 bps quote label by its archived entry ask.
Express the training target in basis points of entry notional.
Keep all ten features and the same Huber recipe, positive
cutoff, common evaluation dates, and dollar outcome tests at
2 and 5 bps. The frozen forward fit is separate.

| Evaluation window | Signals / eligible | Net at 2 bps | Net at 5 bps | Mean per signal / unconditional at 5 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 22 / 319 | +$0.1964 | −$0.4540 | −$0.02064 / −$0.06918 |
| Validation | 7 / 78 | −$0.4829 | −$0.6973 | −$0.09962 / −$0.09121 |
| September–November 2026 | 8 / 40 | +$0.7871 | +$0.5127 | +$0.06409 / −$0.10185 |

Normalization recovered a gain in the latest window at both
costs. The fit still failed the screen, with a loss in exploration
at 5 bps and losses in validation at both costs. Reproduce with
`huber.py --pooled-older --normalize-target`.

## Pooled fit trained at the stricter cost

Train on 5 bps per-side dollar net rather than the original
2 bps target. Keep the pooled dates, ten features, Huber
recipe, zero cutoff, and all common evaluation dates. Evaluate
both costs under the same historical gate. The hypothesis is
that aligning the target cost with the harder test improves
the selection of dates that can absorb that cost.

| Evaluation window | Signals / eligible | Net at 2 bps | Net at 5 bps | Mean per signal / unconditional at 5 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 1 / 319 | −$0.3300 | −$0.3601 | −$0.36006 / −$0.06918 |
| Validation | 1 / 78 | −$1.0005 | −$1.0311 | −$1.03114 / −$0.09121 |
| September–November 2026 | 3 / 40 | +$1.2812 | +$1.1779 | +$0.39264 / −$0.10185 |

The stricter target cut pooled selections from 33 to five and
failed the gate. Its one selection in each of exploration and
validation lost at both costs. Reproduce with
`huber.py --pooled-older --strict-cost`.

## Pooled ridge comparison

Use unweighted ridge on the same 954 pooled 2 bps dollar labels,
features, scaling, and penalty. Compare the original positive
score rule on the same later dates at both costs. The earlier
791-example pooled ridge used a different training sample.

| Evaluation window | Signals / eligible | Net at 2 bps | Net at 5 bps | Mean per signal / unconditional at 5 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 16 / 319 | +$4.3116 | +$3.8491 | +$0.24057 / −$0.06918 |
| Validation | 8 / 78 | +$0.6572 | +$0.4129 | +$0.05161 / −$0.09121 |
| September–November 2026 | 8 / 40 | −$0.7427 | −$1.0167 | −$0.12709 / −$0.10185 |

Ridge improved pooled net in all three windows and recovered
validation profitability. It still lost at both costs and
trailed unconditional per signal in September–November.
Reproduce with `huber.py --pooled-older --ridge`.

## Historical screen across the related fits

Use the eight saved Huber-family and pooled-ridge masks listed
by the audit. Within each window, jointly permute the paired
2 and 5 bps quote outcomes within each ISO week. Keep all
candidate dates, weekly counts, and cross-candidate signal
overlap fixed. Over 20,000 draws with seed 20261128, count how
often any candidate passes the existing historical screen and
how often the original Huber does. This is a conditional
reference for the listed fits on examined data.

Only the original 2022–2024 Huber fit passed on the observed
dates. Under the within-week permutations, that fit passed
671/20,000 draws (3.36%). At least one of the eight candidate
masks passed 6,184/20,000 draws (30.92%). The latter includes
the older-only fit, pooled Huber and its three variants, pooled
ridge, and cross-era agreement.

The calculation conditions on the saved dates and weekly
exposure. It does not model the full research search or test
independent profitability. Reproduce with
`family_permutation.py` in the experiment directory.

## Recent account-level replay

Run the frozen Huber selections through the registered historical
account simulator on the September–November 2026 calendar.
Use the 40 common quote-covered dates as the unconditional
attempt set, and keep the original portfolio sizing, risk limits,
protective exits, entry cap, and cost. Include cash. The 20-close
minimum still determines whether the sample is large enough
for a candidate verdict.

| Arm | Candidate dates | Closed trades | Net | Net per close | Terminal halt |
| --- | ---: | ---: | ---: | ---: | --- |
| Huber | 8 | 7 | +$4.32 | +$0.62 | None |
| Unconditional | 40 | 39 | −$8.58 | −$0.22 | None |
| Cash | 0 | 0 | $0.00 | — | None |

All arms processed the same 42 exchange sessions. The Huber
account exceeded both controls on net, but seven closes are
below the 20-close minimum. This is a historical account
simulation, with no observed executions. Reproduce with
`account_later.py` in the experiment directory.

Apply the same account-level comparison separately to the
exploration and validation calendars. Restart each account at
the beginning of each window and keep the unconditional arm
on the corresponding quote-covered dates.

| Window | Huber closes / net | Unconditional closes / net | Unconditional terminal halt |
| --- | ---: | ---: | --- |
| Exploration | 37 / −$10.90 | 51 / −$30.01 | Drawdown after 55 sessions |
| Validation | 3 / +$4.45 | 57 / −$29.56 | Drawdown after 62 sessions |

Huber completed both calendars without a terminal halt. Cash
remained flat. Exploration reached the minimum close count and
lost money. Validation gained but had only three closes. The
unconditional halts also shortened its exposure, so its
per-close results cover fewer sessions. The account-level
replay remains unverified on new forward dates.

Group the Huber account closes by their simulator exit reason.
For each group, compare account net with the 5 bps fixed-clock
quote net on those same dates, multiplying each one-share quote
result by its simulator share count for an illustrative matched
exposure. Report wins, losses, and the result after omitting the
single worst and best account close. This is descriptive. The
linear quote scaling is an attribution device, with proportional
per-share fees assumed and no order-size fill claim.

| Window | Scheduled closes / net | Protective exits / net | Account net without worst close | Account net without best close |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 18 / +$14.76 | 19 / −$25.66 | −$8.72 | −$14.48 |
| Validation | 2 / +$5.82 | 1 / −$1.38 | +$5.82 | +$0.45 |
| September–November | 3 / +$9.40 | 4 / −$5.08 | +$6.55 | −$0.58 |

All 19 protective exits in exploration lost money. On those
same dates with the same simulated share counts, the scaled
fixed-clock loss was $14.02. In September–November the scaled
fixed-clock loss on protective-exit dates was $8.44, larger
than the simulator's $5.08 loss. These paired differences also
include entry-price and fee differences. Exploration remained
negative without its worst close, and the most recent replay
turned negative without its best close.

For the protective exits alone, compare the recorded close
with a counterfactual sale five minutes before the exchange
close. Retain the original cap fill and quantity. Apply the
same adverse bar price and sell fee. Require visible bars
through that later mark, and keep the rest of the account
path fixed. This isolates trade-level exit timing and leaves
account-level risk carry outside the counterfactual.

| Window | Paired stops | Scheduled exit better / worse | Scheduled minus protective net |
| --- | ---: | ---: | ---: |
| Exploration | 19 | 12 / 7 | +$9.59 |
| Validation | 1 | 1 / 0 | +$0.35 |
| September–November | 4 | 1 / 3 | −$3.68 |

All scheduled marks had complete intervening coverage. The
scheduled substitution would have reduced the exploration
loss, with a residual loss of roughly $1.31 on the fixed
account path. In the latest window, protective exits saved
$3.68 versus holding to the scheduled sale. The mixed result
does not support removing the stop from the registered
account replay.

On the same stopped trades, measure the maximum additional
open loss between the actual stop fill and the scheduled exit.
Mark the additional exposure at each visible minute close
using the original cap and quantity. Compare the worst mark
with the realized stop loss. This counterfactual exposure
measure leaves portfolio risk-state transitions outside scope.

| Window | Stops with additional open downside | Worst additional open downside |
| --- | ---: | ---: |
| Exploration | 17 / 19 | $4.45 |
| Validation | 1 / 1 | $1.10 |
| September–November | 3 / 4 | $3.35 |

The exploration substitution improved the eventual exits in
aggregate, while exposing most stopped trades to a lower
interim mark than their realized stop result. Comparing the
endpoints alone would miss that exposure.

### Quote audit at the modeled stop fill times

Retrieve five seconds of raw XLF SIP quotes starting at each
of the historical Huber account's modeled protective exit
fill times. Use the fixed-clock benchmark's same 250 ms and
one-second validity rules. Compare the displayed bid with
the simulator's adverse sale price, then compare the bid
after 5 bps of additional slippage. Keep simulated positions
unchanged. The result audits price assumptions and does not
establish executed fills or displayed size for the whole position.

| Quote delay | Usable stop marks | Displayed bids above bar sale | Median displayed advantage | Bids above bar sale after 5 bps | Median advantage after 5 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| 250 ms | 23 / 24 | 23 / 23 | 7.90 bps | 22 / 23 | 2.89 bps |
| One second | 24 / 24 | 24 / 24 | 7.92 bps | 23 / 24 | 2.92 bps |

The simulated stop sale was below the initial displayed bid
at every usable mark, and it was below most bids even after
the additional stress. The frozen replay outcomes are
unchanged. Reproduce with `account_later.py --audit-stop-quotes`.

### Displayed size at the audited stop marks

Check the bid size at the same selected ticks against the
simulated position size. Historical SIP size is in round lots
before November 3, 2025 and in shares starting on that date.
Use 100 shares per historical XLF round lot. Compare displayed
quantity only, with no assumption that it remains available
when an order arrives. [Alpaca historical quote schema](https://docs.alpaca.markets/us/v1.4.2/reference/stockquotesingle-1)

The simulated stop positions ranged from two to six shares.
Displayed size covered the full position at all 23 usable
250 ms marks and all 24 one-second marks. The minimum
displayed bid sizes were 3,600 and 3,500 shares respectively.
The audit does not establish broker receipt, routing, or fill.

### Account sensitivity to audited stop prices

For each stopped trade, substitute the one-second bid after
5 bps of adverse slippage and recompute the original sell fee
at that position size. Keep entries, scheduled exits and all
later sizing and risk decisions fixed. Sum the difference
from original net by historical window. This is a price
sensitivity with fixed positions and no modeled queue.

| Window | Repriced stops | Net adjustment | Account net with repriced stops |
| --- | ---: | ---: | ---: |
| Exploration | 19 / 19 | +$2.07 | −$8.82 |
| Validation | 1 / 1 | +$0.03 | +$4.47 |
| September–November | 4 / 4 | +$0.42 | +$4.74 |

All stopped trades had usable one-second bids. Repricing them
did not change which historical windows were profitable or
which reached the minimum close count. Reproduce with
`account_later.py --audit-stop-quotes`.

### Quote audit at modeled entry fill times

For each closed Huber trade, archive five seconds of raw XLF SIP
quotes from the simulated entry fill mark. Use the existing valid
250 ms and one-second quote rules. Compare the ask with the resting
cap, and then compare the ask after 5 bps adverse slippage. A quote
after the simulated fill is a contemporaneous price benchmark only.
It does not determine whether the resting order would have filled.

| Quote delay | Usable entry marks | Raw ask at or below cap | Median raw ask minus cap | Stressed ask at or below cap | Median stressed ask minus cap |
| --- | ---: | ---: | ---: | ---: | ---: |
| 250 ms | 47 / 47 | 44 / 47 | −7.58 bps | 31 / 47 | −2.59 bps |
| One second | 47 / 47 | 44 / 47 | −8.15 bps | 31 / 47 | −3.15 bps |

Three displayed asks at each delay were above the modeled cap.
After the stress, 16 asks at each delay were above the cap.
These observations show where an immediate buy at these
later marks would have exceeded the cap. The resting-order
replay and its inferred fills are unchanged. Reproduce with
`account_later.py --audit-entry-quotes`.

### Quote evidence within the modeled entry minute

The frozen historical client supports quotes but has no trade
endpoint. For every closed Huber trade, collect the one-minute
XLF SIP quote window ending at the inferred entry mark, excluding
the mark itself. Require unambiguous, positive, uncrossed quotes
with positive size. Count trades with any ask at or below the
original resting cap. This tests contemporaneous quote availability
and leaves actual queue placement and execution unverified.
