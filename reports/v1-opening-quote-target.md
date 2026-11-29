# Opening model fitted to displayed quote outcomes

Fit the existing ten XLF/SPY opening features to historical
one-share net from the 10:02 displayed ask to the 15:55 displayed
bid, with 2 bps added slippage per side and the sell fee. Train
only on the exploration dates with complete time-visible features
and quote endpoints. Standardize on training data and retain
the original ridge penalty of 10 and the strictly positive
prediction threshold. Score validation and the existing
September–November archive without refitting.

Compare selected dates with an unconditional entry on all covered
dates. Require positive net and a lead per entry versus the
unconditional entry at both 2 and 5 bps in both evaluation periods.
This compares quote prices using fixed-clock entries. It leaves
fills and portfolio risk unverified and does not change the
registered forward models. Both evaluation archives have been
examined for other hypotheses.

The ridge fit used 319 exploration examples.

| Evaluation window | Added slippage per side | Selected / covered dates | Selected net | Selected net per date | Unconditional net per date |
| --- | ---: | ---: | ---: | ---: | ---: |
| Validation | 2 bps | 31/78 | −$1.77 | −$0.0572 | −$0.0605 |
| Validation | 5 bps | 31/78 | −$2.72 | −$0.0878 | −$0.0912 |
| September–November | 2 bps | 14/40 | −$2.58 | −$0.1842 | −$0.0682 |
| September–November | 5 bps | 14/40 | −$3.06 | −$0.2185 | −$0.1019 |

The quote-target model selected a larger share of dates than the
frozen opening models typically did. Its selected net was negative
under both costs in both windows, and it trailed the unconditional
entry in the later window. It failed the promotion gate.

Reproduce with `uv run python data/v1-opening-quote-target/screen.py`.

## Out-of-sample forecast diagnostics

Keep the fitted 2 bps forecasts and compare with the training mean
as a constant forecast. On each evaluation window, report mean
absolute error, Spearman rank correlation, and realized mean in the
positive and nonpositive prediction groups. This uses the same labels
and no new fit.

| Window | Scored | Rank correlation | Model absolute error | Constant absolute error | Positive-score realized mean | Other realized mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Validation | 78 | +0.159 | $0.302 | $0.308 | −$0.057 | −$0.063 |
| September–November | 40 | −0.136 | $0.391 | $0.355 | −$0.184 | −$0.006 |

The small validation ranking advantage reversed in the later sample.
The constant forecast was more accurate there. The diagnostics give
no reason to adjust the entry threshold on these dates.

Reproduce with `uv run python data/v1-opening-quote-target/calibration.py`.

## Paired comparison with the frozen opening scores

Join all four models by date and use the same 2 bps quote outcome.
Keep each model's strictly positive signal threshold. Report score
rank correlation and selected net on the same covered dates.
This historical benchmark does not replay any parent model's
resting order or protective exit.

| Window | Model | Selected / common dates | Quote net at +2 bps | Score rank correlation |
| --- | --- | ---: | ---: | ---: |
| Validation | Quote trained | 31/78 | −$1.77 | +0.159 |
| Validation | Combined | 1/78 | +$0.54 | +0.091 |
| Validation | Signed volume | 1/78 | +$0.54 | +0.016 |
| Validation | SPY only | 1/78 | +$0.54 | +0.109 |
| September–November | Quote trained | 14/40 | −$2.58 | −0.136 |
| September–November | Combined | 7/40 | +$0.37 | −0.001 |
| September–November | Signed volume | 6/40 | +$0.05 | +0.050 |
| September–November | SPY only | 4/40 | −$0.78 | +0.010 |

All three frozen models selected the same validation date.
Their later rank correlations were close to zero. The quote-trained
model traded more frequently but lost money on the paired sample.
This does not add a forward model.

Reproduce with `uv run python data/v1-opening-quote-target/paired.py`.

## Robust quote-target fit

Keep the original quote target, ten features, training dates,
regularization strength, and positive-score threshold. Apply the
same Huber fitting method used in the earlier stop-aware study.
Set the transition at 1.345 times the normal-consistent MAD of
the training ridge residuals. Score the same untouched-by-fitting
validation and later dates with the original 2 and 5 bps gate.

The robust fit converged in 20 iterations with a training transition
of $0.383 per share.

| Window | Selected dates | Net +2 bps | Net +5 bps | Selected net per date at +2 bps | Unconditional net per date at +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Validation | 30/78 | −$0.88 | −$1.80 | −$0.0294 | −$0.0605 |
| September–November | 18/40 | −$2.30 | −$2.91 | −$0.1276 | −$0.0682 |

The robust fit reduced the losses relative to the squared-error fit,
but the selected net remained negative in both windows and trailed
the later unconditional benchmark per date. It failed the gate.

Reproduce with `uv run python data/v1-opening-quote-target/huber.py`.

## Expanding chronological quote fit

Start from the exploration training sample. For each validation
and later date, refit the same ridge model using all prior
quote-covered outcomes, predict, then append the current outcome
for the next date. Recompute scaling on the prior sample only.
Do not fill the gap between the archived windows. Keep the 2 bps
target, strictly positive signal and original gate. Compare with
the frozen quote fit on identical evaluation dates.

| Window | Selected dates | Net +2 bps | Net +5 bps | Selected net per date at +2 bps | Unconditional net per date at +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Validation | 27/78 | −$1.33 | −$2.16 | −$0.0493 | −$0.0605 |
| September–November | 9/40 | −$3.16 | −$3.47 | −$0.3507 | −$0.0682 |

Both date and outcome sets matched the frozen quote replay. The
first forecast also matched, and the training count increased by
exactly one after each forecast. The expanding fit reduced the
validation loss and worsened the later loss. It failed the gate.

Reproduce with `uv run python data/v1-opening-quote-target/expanding.py`.

## Recency-weighted chronological quote fit

Keep the expanding protocol, but exponentially discount older
observations with a half-life of 63 observed trading sessions,
half the fixed forward horizon. This half-life is set by calendar
design. Use training-only weighted feature means and variances
and the weighted target mean. Normalize the weights so their
sum equals the training count and retain the ridge penalty of 10.
Apply the same threshold, quote targets, and evaluation gate.

| Window | Selected dates | Net +2 bps | Net +5 bps | Selected net per date at +2 bps | Unconditional net per date at +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Validation | 25/78 | +$0.41 | −$0.35 | +$0.0164 | −$0.0605 |
| September–November | 9/40 | −$2.90 | −$3.21 | −$0.3226 | −$0.0682 |

The validation gain failed the stricter cost stress and did not
carry into the later window. Dates, outcomes, and available prior
training counts were identical to the unweighted expanding replay.

Reproduce with `uv run python data/v1-opening-quote-target/recency.py`.

## Recency intercept control

Keep the recency-weighted fit and benchmark it against its own
training-only weighted intercept, without feature contributions.
Use the same positive threshold and 2 bps target. Verify the
feature scores against the saved recency run. Report overlaps and
outcomes on common dates.

| Window | Intercept-only signals | Feature-model signals | Selected feature net | Net on dates both skipped |
| --- | ---: | ---: | ---: | ---: |
| Validation | 0 | 25 | +$0.41 | −$5.13 |
| September–November | 0 | 9 | −$2.90 | +$0.18 |

The recency-weighted training mean never turned positive. The
features produced all entries, including the later losses. The
intercept comparator earned zero by staying in cash. This isolates
selection from the rolling base rate and does not add an entry rule.

Reproduce with
`uv run python data/v1-opening-quote-target/recency_intercept.py`.

## Profit-sign fit

Use the same exploration features and split. Fit a logistic model
to whether the 2 bps quote outcome is strictly profitable.
Standardize features on training data, use the existing numeric
penalty of 10 on coefficients, and leave the intercept unpenalized.
Signal only above 50% estimated probability. Keep the original
dollar-net promotion gate, report the realized profitable share
among selections, and evaluate without refitting.

| Window | Selected dates | Profitable at +2 bps | Net +2 bps | Net +5 bps | Selected / unconditional net per date, +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Validation | 32/78 | 16/32 | −$0.69 | −$1.67 | −$0.0217 / −$0.0605 |
| September–November | 19/40 | 9/19 | −$2.41 | −$3.06 | −$0.1269 / −$0.0682 |

The fit converged and scored the original comparison dates. Half
the validation selections were profitable at the primary cost,
but aggregate net was negative. The later selections lost more per
date than the unconditional control. This fit failed the net gate.

Reproduce with `uv run python data/v1-opening-quote-target/profit_sign.py`.

## Profit-sign payoff attribution

Keep predictions and evaluate the same 2 bps quote outcomes.
For positive predictions, report the average profitable and
losing trade and the hit rate needed to break even at those
observed payoff sizes. Report the other dates for context.

| Window | Group | Wins / losses | Mean win | Mean loss magnitude | Break-even win share |
| --- | --- | ---: | ---: | ---: | ---: |
| Validation | Selected | 16/16 | $0.2434 | $0.2867 | 54.1% |
| Validation | Other | 17/29 | $0.3501 | $0.3440 | 49.6% |
| September–November | Selected | 9/10 | $0.3253 | $0.5339 | 62.1% |
| September–November | Other | 12/9 | $0.2271 | $0.3380 | 59.8% |

No outcome was flat. Selected winners were smaller than the losses
in both windows, especially in September–November. The break-even
shares describe the realized payoff mix and were not used as
thresholds.

Reproduce with `uv run python data/v1-opening-quote-target/payoff.py`.

## Conditional payoff fit

Keep the profit-sign probabilities. Separately fit ridge models
for positive and nonpositive outcome magnitudes on the same
exploration sample, using the global training feature scaling and
penalty of 10. Regress nonnegative magnitudes and clip negative
predictions to zero. Multiply each magnitude by its class
probability and subtract the estimated loss from the estimated
win. Keep the strictly positive net forecast threshold, and the
original 2 and 5 bps evaluation gate.

| Window | Selected dates | Profitable at +2 bps | Net +2 bps | Net +5 bps | Selected / unconditional net per date, +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Validation | 24/78 | 10/24 | −$1.89 | −$2.62 | −$0.0786 / −$0.0605 |
| September–November | 12/40 | 4/12 | −$2.78 | −$3.19 | −$0.2319 / −$0.0682 |

Modeling payoff sizes reduced the number of selections, but losses
rose relative to the profit-sign model in both windows. The fit
failed the net and comparison criteria.

Reproduce with
`uv run python data/v1-opening-quote-target/conditional_payoff.py`.

## Shared-date execution timing sensitivity

Keep the six saved quote-model predictions and their positive-score
thresholds. On dates with both execution quote pairs, compare the
250 ms and 1,000 ms marks at 2 bps added slippage. Use the same
mark delay at entry and exit. This changes the execution benchmark
only, with no changes to model observation timing or fitting.

| Fit | Validation 250 ms / 1 s | September–November 250 ms / 1 s |
| --- | ---: | ---: |
| Frozen ridge | −$1.39 / −$1.33 | −$2.58 / −$2.60 |
| Huber | −$0.50 / −$0.47 | −$2.30 / −$2.31 |
| Expanding ridge | −$1.33 / −$1.29 | −$3.16 / −$3.16 |
| Recency weighted | +$0.41 / +$0.45 | −$2.90 / −$2.89 |
| Profit sign | −$0.69 / −$0.65 | −$2.41 / −$2.44 |
| Conditional payoff | −$1.51 / −$1.50 | −$2.78 / −$2.82 |

The common sample contains 76 validation dates and all 40 later
dates. The largest absolute change in a fixed-selection total was
about six cents. No sign or gate result changed because of
execution timing on the paired dates.

Reproduce with
`uv run python data/v1-opening-quote-target/execution_delay.py`.

## Displayed-price cost floor on fixed signals

Keep all six prediction traces, entry decisions, and 250 ms execution
marks fixed. Compare the displayed ask-to-bid net after the sell fee
with the same dates at 2 and 5 bps additional slippage. Include
every date used by the parent replay. This scenario removes extra
slippage while retaining the observed bid–ask prices.

| Fit | Validation displayed net | September–November displayed net |
| --- | ---: | ---: |
| Frozen ridge | −$1.14 | −$2.26 |
| Huber | −$0.27 | −$1.89 |
| Expanding ridge | −$0.78 | −$2.95 |
| Recency weighted | +$0.92 | −$2.70 |
| Profit sign | −$0.04 | −$1.98 |
| Conditional payoff | −$1.40 | −$2.51 |

All six remained negative in the later window even at displayed
prices. Removing the extra markup and markdown did not resolve
the selection losses. The observed spread and the sell fee remain
in these totals. Reproduce with
`uv run python data/v1-opening-quote-target/cost_floor.py`.

## Midpoint attribution

On the fixed selections, reconstruct both sides of each 250 ms
entry and exit quote from the original verified snapshots. Split
the displayed-price outcome into the midpoint move, the two
half-spreads, and the fee. Midpoints are reference prices and do
not represent executable trades.

| Fit | Validation midpoint move | September–November midpoint move | Later spread and fee | Later displayed net |
| --- | ---: | ---: | ---: | ---: |
| Frozen ridge | −$0.21 | −$1.84 | $0.42 | −$2.26 |
| Huber | +$0.63 | −$1.35 | $0.54 | −$1.89 |
| Expanding ridge | +$0.03 | −$2.68 | $0.27 | −$2.95 |
| Recency weighted | +$1.67 | −$2.43 | $0.27 | −$2.70 |
| Profit sign | +$0.92 | −$1.41 | $0.57 | −$1.98 |
| Conditional payoff | −$0.68 | −$2.15 | $0.36 | −$2.51 |

Every later selection group lost money at the midpoint. The replay
verified both quote snapshots for each required date and reconciled
the midpoint, spread, and fee to the saved displayed-price outcome.

Reproduce with `uv run python data/v1-opening-quote-target/midpoint_attribution.py`.

## Broad-market-adjusted quote target

For each existing training date, estimate the same-window market
move from the SPY 10:02 and 15:55 completed bar closes. Express it
in approximate XLF dollars by multiplying by the XLF 10:00 close.
Fit one market loading on training data only by regressing the 2 bps
quote outcome on that reference with an intercept. Subtract only
the estimated market component, retaining the quote costs and
intercept in the training target. Use the original features,
ridge penalty, positive threshold and actual unhedged XLF net gates.
Require usable benchmark endpoints when constructing training targets.
The SPY moves are labels and never enter the decision features.

The fit retained all 319 exploration dates and estimated a market
loading of 0.902. Both evaluation date sets and quote outcomes
matched the original model.

| Window | Selected / covered dates | Net +2 bps | Net +5 bps | Selected / unconditional net per date at +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Validation | 4/78 | −$0.42 | −$0.54 | −$0.1051 / −$0.0605 |
| September–November | 10/40 | −$1.48 | −$1.82 | −$0.1479 / −$0.0682 |

Removing the training market component reduced the number of
selections but did not make the unhedged signals profitable.
The model trailed the unconditional entry per date in both windows.

Reproduce with `uv run python data/v1-opening-quote-target/market_adjusted.py`.

## Market-adjusted forecast attribution

On the unchanged market-adjusted selections, calculate the realized
SPY reference component using the training-only loading and the
same fixed endpoint definitions. Compare actual quote net with net
less the reference component. Also report the nonselected cohort on
common benchmark coverage. This is an attribution, with no SPY trade
or hedge simulation.

| Window | Cohort | Dates | Actual XLF net | Estimated market component | Net less market per date |
| --- | --- | ---: | ---: | ---: | ---: |
| Validation | Selected | 4 | −$0.42 | −$0.44 | +$0.0061 |
| Validation | Other | 74 | −$4.30 | +$2.35 | −$0.0899 |
| September–November | Selected | 10 | −$1.48 | −$2.01 | +$0.0531 |
| September–November | Other | 30 | −$1.25 | −$2.77 | +$0.0507 |

All evaluation dates had usable reference marks. The model selected
relative gains in each window, but its later lead over other dates
was about a quarter of a cent per share. Actual unhedged net remained
negative. This decomposition is descriptive and reconciles the saved
fit and predictions exactly.

Reproduce with
`uv run python data/v1-opening-quote-target/market_adjusted_attribution.py`.

## Additive linear fit check

Fit the estimated market component with the same standardized
training features and ridge penalty used for the residual target.
Add the fitted coefficients and intercepts. Compare the result
against the original direct quote model. With fixed features and
penalty, ridge fitting is linear in its targets. This check asks
whether recombining the two fits would produce distinct signals.

The recombined coefficients differed from the direct fit by at most
(1.1 \times 10^{-16}). All 118 out-of-sample entry decisions
matched. Separating and then recombining these components with
identical inputs would duplicate a tested strategy.

Reproduce with `uv run python data/v1-opening-quote-target/component_fit_check.py`.

## Joint quote-fit comparison

Use the common dates for the seven quote-target fits and the three
KRE/TLT augmented fits. Keep every saved positive-score mask,
including where models overlap. At 2 bps, permute the same outcome
vector within ISO weeks for every fit. Measure each fit's excess
over its within-week expectation and scale by that fit's null
standard deviation. Compare the largest observed standardized
excess with the largest in each of 20,000 draws. This descriptive
check covers this model family only and assumes outcomes are
exchangeable within each week.

| Window | Common dates | Weeks | Highest observed standardized excess | Draws matching or exceeding the family maximum |
| --- | ---: | ---: | ---: | ---: |
| Validation | 78 | 17 | +0.470, recency weighted | 16,565/20,000 (82.8%) |
| September–November | 40 | 9 | −0.097, profit sign | 17,073/20,000 (85.4%) |

The best fit in each window was ordinary under this comparison.
The result covers the ten named variants and does not account for
every prior hypothesis. Validation outcomes also influenced the
state of the expanding and recency fits as the window progressed.
The fixed-mask permutation does not replay that feedback and is
descriptive rather than a formal significance test.

Reproduce with `uv run python data/v1-opening-quote-target/family_check.py`.
