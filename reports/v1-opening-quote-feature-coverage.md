# Opening quote feature coverage

Register before collection. For XLF, take the first full session
within each calendar month of the existing exploration and
validation windows, using only the exchange schedule to select
dates. Request historical SIP top-of-book quotes from 09:59 to
10:00 ET, partitioned by split and session. Verify source checksums,
count eligible timestamps and report quote coverage. Only observations
strictly before 10:00 are counted. No strategy performance is computed.

This pilot measures availability for future quote-based research.
The archive has exchange event times and lacks historical receipt
times. Before any decision replay, the feature needs a declared
latency assumption and a calendar-selected sample at larger scale.

| Split | Verified windows | Valid unique timestamps | Fewest in one window | Oldest last quote at decision time |
|---|---:|---:|---:|---:|
| Exploration | 17 | 34,660 | 699 | 8.46 ms |
| Validation | 5 | 9,125 | 1,235 | 7.01 ms |

Every scheduled pilot window returned valid quotes. Quote age here
uses the recorded event clock. The pilot confirms the current
historical collection path and leaves trading performance untested.
The manifest and collector are under
`data/quarantine/opening-quote-feature-coverage/`.

## Quote-imbalance screen registration

Expand collection to every full exchange session in both approved
research splits. For each session, sample the observed XLF top-of-book
size imbalance `(bid_size - ask_size) / (bid_size + ask_size)` at
each UTC second from 09:59:50 through 09:59:59 ET. At a sample time
use the most recent quote with an event time at least 250 ms earlier
and at most one second earlier. This uses a fixed modeled observation
delay because the provider archive lacks receipt times. Reject invalid
or crossed quotes and tied latest timestamps with inconsistent
prices or sizes. Require all ten observations. A strictly positive
mean triggers a long XLF attempt at 10:00. Report results for a
one-second delay using the same bound on age after availability.

Compare against the nonpositive group on the same eligible dates.
Reuse the existing Phase 2 one-share stop-aware XLF outcome on each
date, including the original cap, stop, costs and no-fill treatment.
Require positive net and a higher net per eligible date in both splits
before an account replay. The underlying one-tick hypothesis was
studied with Nasdaq order-book data. The longer horizon, consolidated
quote feed and instrument here are different.
[Gould and Bonart, Queue Imbalance as a One-Tick-Ahead Price Predictor](https://arxiv.org/abs/1512.03492)

The strict ten-observation rule qualified 10 of 22 pilot windows
at 250 ms and 6 of 22 at one second. This check computed features
without reading any labels. Synthetic checks verified that a quote
one millisecond too recent was invisible and that a conflicting
latest timestamp or missing observation made the feature unavailable.
The full collector reuses verified pilot snapshots and checksums.

## Coverage and latency reconciliation

Register before reading the full result. Independently reconcile
every screened cohort against the saved stop-aware labels. On the
dates where both delays qualify, count how often the signal changes
sign. Compare the existing one-share net per date for sessions with
and without a valid feature to expose any coverage-related selection.

The collector verified all 412 windows and found 734,735 valid
distinct timestamps across them. The primary feature qualified
213 windows, 212 of which had a stop-aware outcome. At one second,
194 windows qualified, 193 with outcomes.

| Split | Delay | Candidate dates / fills | Candidate net | Candidate / comparison net per date |
|---|---:|---:|---:|---:|
| Exploration | 250 ms | 95 / 92 | −$11.75 | −$0.124 / −$0.157 |
| Validation | 250 ms | 11 / 11 | −$0.82 | −$0.075 / −$0.111 |
| Exploration | 1 second | 88 / 82 | −$9.80 | −$0.111 / −$0.139 |
| Validation | 1 second | 13 / 13 | −$1.40 | −$0.108 / −$0.133 |

The candidate beat the comparison per date under both delays
and failed the positive-net requirement in every case. Both
delays qualified on 148 labeled dates and differed in sign on
18. At 250 ms, unavailable dates had a mean net of −$0.100 in
exploration and −$0.165 in validation, versus −$0.139 and
−$0.101 across both qualifying cohorts. The direction of the
coverage-related difference varied by split.

Run `screen.py` and `reconcile.py` from the collector directory
paths under `data/quarantine/opening-quote-feature-coverage/`
with `uv run --no-sync python` from the repository root.

## Short-horizon price diagnostic

Register before computing. Move the feature clock ten seconds earlier
to 09:59:50 ET. Use the same 250 ms and one-second delay rules and
the same positive threshold. Measure subsequent midpoint change from
09:59:51 to 09:59:59 using delayed, valid quote observations and the
same freshness requirement. Also measure last bid minus first ask
and the existing one-share sell fee as a displayed-price benchmark.
No simulated order is placed before the strategy's 10:00 entry window.
Compare the positive and nonpositive groups on the same verified
historical archives.

Per-share dollar averages on qualifying dates.

| Split | Delay | Positive dates | Positive midpoint move | Comparison midpoint move | Positive displayed-price net |
|---|---:|---:|---:|---:|---:|
| Exploration | 250 ms | 87 | −$0.0011 | +$0.0002 | −$0.0313 |
| Validation | 250 ms | 25 | +$0.0048 | +$0.0021 | −$0.0252 |
| Exploration | 1 second | 88 | +$0.0002 | −$0.0007 | −$0.0299 |
| Validation | 1 second | 22 | +$0.0032 | +$0.0005 | −$0.0268 |

The primary midpoint difference changed sign across splits. The
displayed-price benchmark averaged a loss at both delays in both
splits. The diagnostic gives no evidence of execution at those
quotes. Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/short_horizon.py`.

## Change in displayed bid and ask supply

Register before computing. Use exactly the ten qualified 10:00
observations per delay from the original quote feature. Compute a
sampled order-flow imbalance across adjacent observations. At an
unchanged bid use the size change; at a higher bid add the new
size, and at a lower bid subtract the old size. For asks, subtract
the size change at unchanged price, add the old size when the ask
rises, and subtract the new size when it falls. A positive sum
triggers a long attempt. Sampling skips intermediate quote events,
so this is an adaptation of event-level order-flow imbalance.

Use the same one-share execution outcomes, delays and comparison
as the original quote screen. Keep the positive-net and per-date
advancement requirements in both splits.
[Cont, Kukanov and Stoikov, The Price Impact of Order Book Events](https://arxiv.org/abs/1011.6402)

At 250 ms, positive sampled flow lost $11.05 on 78 exploration
fills and $3.70 on 24 validation fills. Per eligible date it beat
the exploration comparison by less than half a cent and lagged
validation by 14 cents. It also lost money at the one-second delay.
At the primary delay, flow and the original size-level signal
disagreed on 77 of 212 labeled dates. The sampled flow rule failed
the advancement gate. A second run reproduced the saved output.
Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/flow.py`.

## Same-sample midpoint momentum comparison

Register before computing. On the identical ten observations used
for the level and sampled-flow screens, trigger if the last midpoint
is strictly above the first. Keep eligibility and execution outcomes
fixed. Report both registered delays and compare against the
nonpositive midpoint cohort. This tests whether quote price movement
alone is informative at the original 10:00 decision horizon.

| Split | Delay | Candidate fills | Candidate net | Candidate / comparison net per date |
|---|---:|---:|---:|---:|
| Exploration | 250 ms | 49 | −$7.86 | −$0.154 / −$0.132 |
| Validation | 250 ms | 17 | −$2.48 | −$0.146 / −$0.066 |
| Exploration | 1 second | 43 | −$6.02 | −$0.137 / −$0.118 |
| Validation | 1 second | 15 | −$2.99 | −$0.200 / −$0.080 |

The midpoint rule lost money and lagged its comparison in every
case. The size-level rule's relative advantage was specific to its
selection on the common sample, and its net remained negative.
The shared runner reproduced the sampled-flow artifact unchanged.
Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/flow.py --midpoint`.

## Quote confirmation on frozen model closes

Register before computing. Join the primary 250 ms size-level
signal to the frozen combined and signed-volume exploration and
validation closed-trade traces. Report realized contribution for
positive, nonpositive, and unavailable quote observations. Keep
both historical accounts unchanged. This decomposition cannot
estimate account sizing or execution after screening out trades.

| Model and split | Positive contribution (closes) | Nonpositive contribution (closes) | Unavailable contribution (closes) |
|---|---:|---:|---:|
| Combined, exploration | −$2.00 (5) | −$1.16 (1) | +$3.28 (2) |
| Signed volume, exploration | +$1.58 (6) | −$1.16 (1) | +$4.44 (2) |
| Both, validation | $0.00 (0) | $0.00 (0) | +$1.82 (1 shared) |

All four account totals reconciled. The positive quote cohort
contained none of the validation evidence and accounted for a loss
in the combined model's exploration trace. This gives no basis
for adding the strict filter to a frozen model.

Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/model_overlap.py`.

## Missing-feature causes

On all 412 verified quote windows, attribute every sample failure
to missing history, stale observation, conflicting latest quotes,
or invalid price or size. Reconcile valid windows to the original
feature output. Inspect the shared validation trade by the same
rules. This audit keeps the feature and quote latency fixed.

Staleness dominated. At 250 ms, stale observations affected
139 exploration windows and 38 validation windows. Conflicting
latest quotes affected 26 and 11, respectively. Some windows
had both causes. At one second, the stale counts were 167 and
37, and the conflict counts were 23 and 12. The April 2 shared
validation trade failed because one observation exceeded the
freshness limit at each delay. No causes involving missing
history or invalid prices or sizes were observed. The audit
reproduced eligibility across all 824 window-delay combinations.
Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/missing.py`.

## Event-sampled size imbalance

Register before computing. At 10:00, use the mean size imbalance
over distinct unambiguous quote timestamps in the ten seconds
ending at the modeled observation cutoff. Give every timestamp
equal weight. Reject the session if the latest quote is invalid,
conflicted, or older than 750 ms at that cutoff. Use both existing
delays, with 250 ms primary. Compare strictly positive signals with
the nonpositive group using the same stop-aware labels. This
sampling can overweight bursts of quote updates. Require positive
net and a per-date advantage in both splits before portfolio replay.

At 250 ms, event sampling qualified 404 labeled dates versus
212 under the strict clock-sampled feature. The positive group
lost $21.54 on 162 exploration fills and $5.18 on 36 validation
fills. Its net per date lagged the comparison in both splits.
Both windows also lost money at the one-second delay. The wider
coverage did not carry forward the original per-date advantage.

Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/event_levels.py`.

## Common-date sampling comparison

Register before computing. For each delay, restrict the event and
clock rules to dates where both qualified. Reconcile the event
rule's common cohort and event-only cohort to its full screen.
Report per-date advantage over the nonpositive group for each
common-date rule, plus the number of different signals.

Differences below are positive minus nonpositive net per eligible
date, in dollars.

| Split | Delay | Common dates | Clock on common | Event on common | Event on added dates |
|---|---:|---:|---:|---:|---:|
| Exploration | 250 ms | 172 | +$0.030 | +$0.046 | −$0.081 |
| Validation | 250 ms | 38 | +$0.051 | +$0.005 | −$0.020 |
| Exploration | 1 second | 147 | +$0.029 | +$0.063 | −$0.117 |
| Validation | 1 second | 39 | +$0.024 | +$0.080 | −$0.067 |

Both methods retained a relative advantage on common dates.
The event-only cohort reversed that comparison in every case.
Positive-signal net stayed negative in all reported cohorts.
Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/common_dates.py`.

## Decision-time spread calibration

Register before computing. At the existing 250 ms modeled delay,
take the latest recorded quote before the cutoff with the same
750 ms freshness and validity checks. Report the distribution of
quoted spread in basis points by split and reconcile the input
snapshots. Compare it with the spread used by the original XLF
replay. This measures the displayed spread at decision time.

| Split | Available | Median spread (bps) | Mean spread (bps) | 10th–90th percentile (bps) |
|---|---:|---:|---:|---:|
| Exploration | 325 / 329 | 1.949 | 2.013 | 1.854–2.129 |
| Validation | 81 / 83 | 1.943 | 1.951 | 1.877–2.031 |

The registered 1.954 bps spread is within 0.011 bps of both
decision-time medians. The exploration mean is 0.059 bps higher.
These observations give no basis for a material reduction
in the fixed spread assumption. Entry and exit execution can
occur later than these snapshots. Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/spread.py`.

## Quote features added to the frozen opening score

Register before fitting. Use the primary 250 ms common eligible
dates. Fit two linear ridge models on exploration and score
validation without updates. The baseline input is the frozen
combined opening model's predicted net. The challenger adds
average size imbalance and sampled order-flow imbalance. Both
models use exploration-only standardization, an unpenalized
intercept, and the project's penalty of 10. Enter only if the
predicted one-share net is strictly positive. Use the same
stop-aware labels and report always attempt and cash.

Advancement requires positive validation net and a per-date
advantage over the baseline and always attempt. Validation has
already been examined in earlier research, so a passing result
would still need a new chronological confirmation.

| Arm | Exploration fills and net | Validation fills and net |
|---|---:|---:|
| Recalibrated opening score | 3 / −$0.40 | 0 / $0.00 |
| Score plus two quote inputs | 3 / −$0.40 | 0 / $0.00 |
| Always attempt | −$24.01 net | −$3.92 net |
| Cash | $0.00 net | $0.00 net |

The fit used 173 exploration dates and evaluated 39 validation
dates. Adding quotes moved the highest validation forecast from
−$0.079 to −$0.076 per share. Both rejected every validation date
and therefore tied cash. The challenger failed the advancement
requirement. The repeat run reproduced the saved artifact.
Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/conditioned_model.py`.

## Decision-spread eligibility check

Register before computing. Use the project instrument screen's
existing 2 bps spread value as a fixed per-decision diagnostic.
For qualifying 250 ms quote observations, compare the frozen
one-share labels at or below 2 bps with the labels above it.
Also report what the threshold would retain from both opening
models' attempts, with original outcomes held fixed. The 2 bps
instrument median rule stays intact. No forward settings change.

| Split | All dates at or below 2 bps | All dates above 2 bps | Model attempts retained |
|---|---:|---:|---:|
| Exploration | −$0.136 per date | −$0.091 per date | 4 of 8 combined, 4 of 9 signed volume |
| Validation | −$0.107 per date | −$0.202 per date | 0 of 1 for each model |

The filter would retain the same four negative-net exploration
trades for both models, totaling −$0.50 per share across those
trades. It would remove their shared winning validation trade.
The all-date comparison flips direction across splits.

Reproduce with
`uv run --no-sync python data/quarantine/opening-quote-feature-coverage/spread_gate.py`.
