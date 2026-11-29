# Intraday Treasury context for XLF opening continuation

Test whether a simultaneous decline in long-duration Treasury
prices identifies stronger XLF continuation. At 10:00 ET, use the
existing aligned XLF and SPY opening signal. Require 30 usable
opening bars for TLT, selected for its exposure to long-duration
Treasuries. Keep an aligned signal when TLT is below its own open
and compare against aligned signals when TLT is flat or higher.
TLT is a price proxy, not a direct measure of the yield curve.

Use the same resting-order model and 10:02–15:55 quote benchmark
as the earlier macro signals. Require positive net and a per-date
lead in both original windows with 2 bps of quote slippage per side.
Use only fixed existing historical dates. TLT is context only.

[iShares TLT fact sheet](https://www.ishares.com/us/literature/fact-sheet/tlt-ishares-20-year-treasury-bond-etf-fund-fact-sheet-en-us.pdf)

Verified raw SIP context contained 129,360 regular-session TLT
minutes in exploration and 32,369 in validation. All three ETFs
required 30 usable opening bars on the scored day.

| Window | Candidate dates | Resting bar net (fills) | Quote net at +2 bps (dates) | Quote net per date, candidate / control |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 59 | −$2.91 (57) | +$1.44 (57) | +$0.0253 / −$0.0247 |
| Validation | 17 | −$1.82 (17) | −$0.35 (16) | −$0.0219 / −$0.1262 |

The signal beat the quote comparison per date in both windows
but failed to produce positive validation net. The resting replay
lost money in both windows. The rule failed the promotion gate.

Reproduce with `evaluate.py` under
`data/quarantine/tlt-opening-context/`.

## Later quote replication

Apply the unchanged three-instrument opening classification to the
pre-existing September–November archive. Require the prior XLF and
SPY close and the same XLF reference marks used in the original
opportunity set. Use the same fixed-clock quote marks and 2 bps
cost and report the 0 and 5 bps comparisons. Do not modify the
registered threshold or execution times.

| September–November cohort | Quote-covered dates | Displayed net | Net +2 bps | Net +5 bps | Net per date +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| TLT fell | 5/5 | −$0.47 | −$0.58 | −$0.75 | −$0.1165 |
| TLT flat or up | 6/6 | −$1.12 | −$1.25 | −$1.46 | −$0.2090 |

The TLT snapshot verified 16,200 regular-session minutes. The
relative advantage persisted, while candidate net was negative at
all three cost assumptions. The continuation rule stays out of
forward evaluation. Reproduce with `later.py` under
`data/quarantine/tlt-opening-context/`.

## Midpoint and cost decomposition

Keep the original quote-covered dates and TLT classification.
Reconstruct the 250 ms XLF quote pairs and separate midpoint
movement, spread, and fees. Compare signal and control averages.
No fills are assumed at midpoints.

| Window | Cohort | Dates | Mean midpoint move | Mean spread and fee | Mean displayed net |
| --- | --- | ---: | ---: | ---: | ---: |
| Exploration | TLT fell | 57 | +$0.07579 | $0.03000 | +$0.04579 |
| Exploration | TLT flat or up | 49 | +$0.02571 | $0.03000 | −$0.00429 |
| Validation | TLT fell | 16 | +$0.02875 | $0.03000 | −$0.00125 |
| Validation | TLT flat or up | 19 | −$0.07579 | $0.03000 | −$0.10579 |

The signal led at the midpoint in both original windows.
Its validation move fell just short of paying the displayed
spread and sell fee even before added slippage. The matched
stressed results reconciled to the original replay row for row.

Reproduce with `midpoint.py` under
`data/quarantine/tlt-opening-context/`.

## Incremental TLT feature

Add the TLT open-to-10:00 fractional change as one feature in the
original quote-target ridge model. Keep its penalty, dates, target,
and zero threshold. Require all 30 timely TLT opening bars. Fit and
evaluate a ten-feature comparison on exactly the same dates, and
apply the original 2 and 5 bps quote-target gate.

| Window | TLT model signals | TLT model net +2 bps | TLT model net +5 bps | Original net +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Validation | 33/78 | −$0.44 | −$1.45 | −$1.77 |
| September–November | 13/40 | −$3.35 | −$3.79 | −$2.58 |

Both fits used 319 exploration dates and identical evaluation
outcomes. The ten-feature fit reproduced its original artifact
exactly. Adding TLT reduced the validation loss but increased
the later loss, and failed the profitability gate.

Reproduce with `quote_target.py` under
`data/quarantine/tlt-opening-context/`.

## Short-horizon comparison

Keep every original signal and control classification. Compare
the 10:02 close with the 10:30 close and apply the fixed-clock
adverse high/low bar model with the original costs. Require both
reference bars to be usable. This examines the early response
without assuming a fill at the reference close.

| Window | Cohort | Dates | Gross move per share | Modeled net per share |
| --- | --- | ---: | ---: | ---: |
| Exploration | TLT fell | 59 | +$0.00221 | −$0.12430 |
| Exploration | TLT flat or up | 51 | −$0.02892 | −$0.14890 |
| Validation | TLT fell | 17 | +$0.02635 | −$0.09852 |
| Validation | TLT flat or up | 20 | −$0.02600 | −$0.15151 |

Every original date had usable reference bars. The gross lead was
already visible between 10:02 and 10:30, but the means were too
small to cover the modeled execution adjustments. This comparison
does not support a shorter executable rule.

Reproduce with `short_horizon.py` under
`data/quarantine/tlt-opening-context/`.

## Joint KRE and TLT quote fit

Add both ETFs' open-to-10:00 fractional moves and require the full
visible opening bars in both. Preserve the original ten features,
quote labels, training period, ridge penalty and zero threshold.
Repeat the ten-feature comparator on the same rows. Use the existing
2 and 5 bps gate in validation and September–November. Evaluate the
joint fit as a separate candidate, without changing existing fits.

| Window | Joint model signals | Joint net +2 bps | Joint net +5 bps | Original net +2 bps |
| --- | ---: | ---: | ---: | ---: |
| Validation | 33/78 | −$0.13 | −$1.14 | −$1.77 |
| September–November | 15/40 | −$3.68 | −$4.19 | −$2.58 |

Both fits used the same 319 training examples and identical
evaluation dates and quotes. The original baseline reproduced
exactly. The joint fit came closer to break-even in validation,
worsened the later result, and failed the gate.

Reproduce with `joint_quote_target.py` under
`data/quarantine/tlt-opening-context/`.

## Same-week quote comparison

Keep the original 2 bps quote marks. Within each week containing
both cohorts, compare selected dates with the mean control outcome
weighted to the same signal count. Do this in all three quote
windows. Report both retained coverage and dollar difference.

| Window | Mixed weeks | Retained signals | Signal net | Control net | Signal less control |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 24 | 29/57 | +$0.77 | +$1.65 | −$0.88 |
| Validation | 10 | 10/16 | −$0.32 | −$0.26 | −$0.07 |
| September–November | 3 | 3/5 | −$1.29 | −$0.90 | −$0.39 |

On the matched subset, the signal trailed in all three periods.
The comparison changes coverage and control selection together,
so it cannot isolate the effect of calendar proximity alone.
Reproduce with `weekly.py` under
`data/quarantine/tlt-opening-context/`.
