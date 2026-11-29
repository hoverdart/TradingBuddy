# Calendar-sampled quote execution benchmark

Register before collection. Use the 22 dates from the calendar-only
opening quote pilot, independent of any model signal or fill. For
XLF, archive raw SIP quotes during the minute before 10:02 and
the minute before 15:55 ET. At each fixed mark, use the latest
unambiguous valid quote with a 250 ms modeled observation delay
and 750 ms maximum age at the cutoff. Skip a pair when either
quote is missing, stale, crossed, or ambiguous.

Compare midpoint change with the displayed entry ask to the
displayed exit bid, subtracting the existing one-share sell fee.
Compare the displayed execution prices with adverse XLF bar prices
at the same endpoints under the original fixed spread and 5 bps
slippage. This describes cost and aggregate long exposure on
calendar-selected dates. There is no assumed order routing or
fill, and no change to forward rules.

| Split | Paired quotes | Median displayed round-trip drag | Median displayed net minus adverse-bar net |
|---|---:|---:|---:|
| Exploration | 16 / 17 | $0.030 | +$0.084 |
| Validation | 4 / 5 | $0.030 | +$0.076 |

All 44 quote snapshots verified. Twenty dates had both usable
marks and eligible bars. The displayed-price benchmark was better
at the median in both splits. This measures the difference between
two benchmarks and leaves actual execution latency, slippage and
fills unmeasured. A repeat run reused the snapshots and reproduced
the output. The sample is too small to recalibrate the existing
execution assumptions by itself.

Reproduce with
`uv run --no-sync --env-file .env python data/quarantine/opening-calendar-quote-execution/audit.py`.

## Post-mark latency benchmark

Register before collecting. On the same 22 pilot dates, archive the
five seconds after each fixed mark. Compare the first observed quote
at or after 250 ms and one second after the mark. Require a valid,
unambiguous quote within 750 ms of the target and use the same ask,
bid, and fee benchmark. Reconcile matched pairs to the pre-mark
estimate rather than comparing different dates. Event timestamps
still do not establish fills or historical receipt time.

| Split | Delay after each mark | Matched dates | Median change from pre-mark net | Range |
|---|---:|---:|---:|---:|
| Exploration | 250 ms | 16 | $0.00 | −$0.02 to +$0.01 |
| Validation | 250 ms | 4 | $0.00 | $0.00 to +$0.01 |
| Exploration | 1 second | 16 | −$0.01 | −$0.02 to +$0.01 |
| Validation | 1 second | 4 | $0.00 | −$0.01 to +$0.03 |

All 44 post-mark snapshots verified, with usable post-mark pairs
on every pilot date. Matching to the earlier benchmark left
20 dates. The fixed post-mark lag changed median displayed net
by at most one cent per share in this sample. A repeated run
reused the archived data and reproduced the output. This measures
quote movement around the scheduled marks. Actual order handling
and slippage remain unmeasured.

Reproduce with
`uv run --no-sync --env-file .env python data/quarantine/opening-calendar-quote-execution/post_mark.py`.

## Full-calendar post-mark extension

Register before collecting. Apply the same post-mark windows and
fixed delays to all 412 full sessions in the approved research splits.
Reuse the verified pilot archives. Compare fixed-clock qualifying
quotes with adverse bars on common dates and report coverage. Cross
the quote benchmarks with the existing strict size-imbalance signal at
the primary delay. Compare the positive and nonpositive groups without
collecting any dates by signal. Treat these as displayed prices and
buy/sell clock benchmarks. Existing resting-order controls and forward
registrations stay fixed.

For the full-calendar comparison, also report the median paired
difference between the two post-mark delays. Match exact dates.
Reconcile displayed-minus-adverse net into the entry price
difference, exit price difference, and sell fee difference on
every usable record. These comparisons describe model sensitivity
and do not identify actual slippage.

The paired attribution passed a rehearsal on all 22 pilot dates
using their verified archives. Entry, exit, and fee differences
reconciled on all 44 usable date-delay records. All 22 dates
paired across delays. The rehearsal used temporary output paths.

Before the full comparison, register slippage stresses of 2 and
5 bps per side using the project's existing scenario values.
Apply them to the displayed ask and bid on the same matched
dates and recompute the sell fee on the stressed sale price.
Report the net under both stresses for the full eligible sample
and each quote-signal cohort. These are modeled sensitivities.

The collector verified 824 snapshots over 412 sessions. At 250 ms,
320 exploration and 79 validation pairs had eligible bars. Values
are aggregate one-share net on the same dates.

| Split and cohort | Dates | Displayed | Displayed + 2 bps per side | Displayed + 5 bps per side | Adverse bars |
|---|---:|---:|---:|---:|---:|
| Exploration, all | 320 | −$5.52 | −$12.05 | −$21.84 | −$35.09 |
| Validation, all | 79 | −$3.14 | −$4.76 | −$7.19 | −$10.66 |
| Exploration, positive imbalance | 93 | −$0.35 | −$2.23 | −$5.05 | −$9.66 |
| Validation, positive imbalance | 11 | −$0.42 | −$0.65 | −$0.99 | −$1.56 |

Displayed prices improved median net over adverse bars by $0.086
and $0.088. Displayed net for the positive-signal group averaged
−$0.004 and −$0.038 per date, against −$0.040 and −$0.017 for
nonpositive dates. The per-date advantage reversed in validation,
and neither sample turned positive. The median change from 250 ms
to one second was zero in both splits across 384 common dates.
The comparison reran against the existing archive and reproduced
the artifact.

Reproduce with `post_mark.py --all-sessions` and
`full_comparison.py` under
`data/quarantine/opening-calendar-quote-execution/`.

## Frozen opening scores under fixed-clock quote prices

Register before computing. Join both original opening models'
saved predictions to the full-calendar displayed-price benchmark
at 250 ms. Preserve the original strictly positive signal. For
each split, report the quote net with zero and 5 bps additional
slippage on the signal dates, the zero-slippage comparison per
date, and Spearman correlation between all available frozen scores
and zero-slippage quote net. This uses the fixed 10:02 and 15:55
benchmark and leaves the stopped resting-order strategies intact.

| Model and split | Signal dates | Displayed net | Net with 5 bps per side | Score rank correlation |
|---|---:|---:|---:|---:|
| Combined, exploration | 8 | +$5.93 | +$5.54 | 0.065 |
| Signed volume, exploration | 9 | +$6.17 | +$5.73 | 0.068 |
| Combined, validation | 1 | +$0.56 | +$0.51 | 0.092 |
| Signed volume, validation | 1 | +$0.56 | +$0.51 | 0.019 |

On the 319 exploration dates and 78 validation dates with both
scores and quotes, comparison means ranged from −$0.038 to −$0.048
per date. The positive-signal subset stayed positive under the
stressed displayed-price benchmark, but ranks measured across
all dates had small correlations. Both validation rows use the
same trade date. This retrospective benchmark leaves the number
of independent validation outcomes unchanged.

Reproduce with
`uv run --no-sync python data/quarantine/opening-calendar-quote-execution/frozen_scores.py`.

## Weekly matched quote benchmark

Register before computing. On the exact common score-and-quote
dates, retain each model's number of signal dates per ISO week.
Draw 10,000 uniform within-week schedules using the project's
existing seed 20261128. Compare the observed dates to matched
net with 5 bps additional slippage per side. Report the exact
expected net, a central 95% simulation interval, and the share
matching or beating the model. The weekly activity pattern was
chosen retrospectively, so these are descriptive reference
distributions on examined dates.

| Model and split | Observed net | Matched expected net | Central 95% matched interval | Matches or beats |
|---|---:|---:|---:|---:|
| Combined, exploration | +$5.54 | +$2.60 | −$0.89 to +$5.51 | 2.33% |
| Signed volume, exploration | +$5.73 | +$1.08 | −$2.90 to +$4.83 | 0.42% |
| Both, validation | +$0.51 | +$0.16 | −$0.15 to +$0.51 | 25.18% |

The validation schedule has one selected date in a four-date
week, so its exact matching rate is 25%. The exploration results
are stronger under this comparison. Those dates were previously
examined, and the models share the same lone validation outcome.
Reproduce with
`uv run --no-sync python data/quarantine/opening-calendar-quote-execution/matched_scores.py`.
