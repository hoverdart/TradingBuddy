# Regional-bank strength during an XLF opening decline

At 10:00 ET, test buying XLF when it is below its regular-session
opening price and KRE is above its own. KRE is fixed as the
regional-bank context because of its investment mandate. Compare
with other XLF-decline dates where KRE is flat or down. Use the
existing exploration and validation windows. Require causal and
positive-volume minute observations for both instruments.

Use the original XLF one-share resting order and the existing
fixed-clock SIP quote benchmark as a separate execution sensitivity.
Require positive net and a lead over its control in both windows
at 2 bps added slippage per side on displayed quotes before
further evaluation. KRE supplies context only.

[State Street KRE fact sheet](https://www.ssga.com/library-content/products/factsheets/etfs/us/factsheet-us-en-kre.pdf)

The KRE snapshots verified 129,355 regular-session minutes in
exploration and 32,368 in validation. The screen uses the pre-existing
XLF resting opportunity set and requires all 30 eligible opening bars
in both instruments.

| Window | Candidate dates | Bar net (fills) | Quote net at +2 bps (dates) | Quote net per date, candidate / control |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 42 | −$5.41 (40) | −$2.90 (40) | −$0.0726 / −$0.0457 |
| Validation | 5 | −$0.86 (5) | −$0.03 (4) | −$0.0077 / −$0.1050 |

The rule lost money in both benchmarks in both windows. It trailed
the quote comparison in exploration and did not pass the gate.
Reproduce with `evaluate.py` in
`data/quarantine/kre-opening-context/`.

## Cross-ETF price comparison

On the original candidate and control dates, compare XLF and KRE
close-to-close moves from 10:00 to 15:55 ET. Require usable exit
reference bars in both ETFs. Report every eligible cohort, including
dates the resting limit missed. XLF minus KRE is a descriptive
relative move. No KRE trade is simulated.

| Window | KRE opening move | Paired / eligible | XLF mean (bps) | KRE mean (bps) | XLF minus KRE (bps) |
| --- | --- | ---: | ---: | ---: | ---: |
| Exploration | Up | 42/42 | −1.33 | −8.17 | +6.84 |
| Exploration | Flat or down | 112/112 | +0.46 | +9.87 | −9.40 |
| Validation | Up | 5/5 | −12.30 | −4.68 | −7.62 |
| Validation | Flat or down | 26/26 | −5.75 | −1.66 | −4.09 |

The exploration gap narrowed because KRE fell more than XLF.
XLF itself fell on average in both signal windows, and it lagged KRE
in validation. Every row reconciled to the original screen.

Reproduce with `price_attribution.py` under
`data/quarantine/kre-opening-context/`.

## Incremental regional-bank feature

Train the fixed-clock 2 bps quote-target ridge model with one added
feature, KRE's 10:00 close relative to its opening price. Keep the
original ten features, penalty, target, and zero threshold. Require
all 30 KRE opening bars. Refit the ten-feature comparator on the
same training dates and score both fits on dates covered by both.
Add KRE coverage to the existing September–November research
archive and retain the quote-target model's promotion gate.

The later snapshot verified 16,200 regular-session minutes.
Both fits used 319 training examples and the same 78 validation
and 40 later outcomes. The ten-feature fit exactly reproduced
the original quote-target artifact.

| Window | KRE model signal dates | KRE model net +2 bps | KRE model net +5 bps | Original net +2 bps | KRE / original per date at +2 bps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Validation | 31 | −$0.89 | −$1.84 | −$1.77 | −$0.0288 / −$0.0572 |
| September–November | 13 | −$2.58 | −$3.02 | −$2.58 | −$0.1982 / −$0.1842 |

Adding KRE reduced the validation loss while leaving later aggregate
net nearly unchanged and worsening the loss per later signal.
The augmented model failed the profitability gate.

Reproduce with `quote_target.py` under
`data/quarantine/kre-opening-context/`.

## Signal overlap

Keep both fits and the paired 2 bps outcomes. Partition their
decisions into shared, KRE-only, baseline-only and neither. Check
whether incremental trades and avoided trades account for the net
difference.

| Window | Shared signal dates | KRE-only dates and net | Baseline-only dates and net | Shared net |
| --- | ---: | ---: | ---: | ---: |
| Validation | 30 | 1, +$0.50 | 1, −$0.38 | −$1.39 |
| September–November | 13 | 0, $0.00 | 1, −$0.0034 | −$2.58 |

The validation improvement consisted of a single swap. The later
fit made no additional positive decisions and avoided one nearly
flat loss. The incremental evidence remains too sparse to
attribute a repeatable improvement to KRE.

## Short-horizon price check

Keep the original KRE classifications and opportunity dates. Compare
XLF from the completed 10:02 close to the 10:30 close to test whether
the catch-up appears soon after the decision. Use the 10:02 high and
10:30 low for a separate modeled execution sensitivity with the
original spread, 5 bps slippage and sell fee. Require usable bars
at both marks. This is a fixed-clock comparison without a resting
order and does not change the registered rule.

| Window | Cohort | Dates | Gross move per share | Modeled net per share |
| --- | --- | ---: | ---: | ---: |
| Exploration | Signal | 42 | −$0.01279 | −$0.13223 |
| Exploration | Control | 112 | −$0.00140 | −$0.12172 |
| Validation | Signal | 5 | −$0.08498 | −$0.20612 |
| Validation | Control | 26 | +$0.00520 | −$0.12252 |

All original dates had both reference bars. The shorter horizon
showed a negative gross move and worse modeled net than controls
in both windows. There is no short-horizon catch-up evidence in
this comparison.

Reproduce with `short_horizon.py` under
`data/quarantine/kre-opening-context/`.

## Bank confirmation on frozen opening signals

Use the saved combined, SPY-only, and signed-volume opening scores.
Retain a positive score only when KRE is strictly above its own
open at 10:00, using the same 30-bar eligibility as the incremental
feature. Compare retained and vetoed dates at the same fixed-clock
2 bps quote prices. Keep the historical comparison descriptive.
Require a positive net and more than a single matched validation
date before considering any registration change.

| Model | Exploration kept / total (kept net) | Validation kept / total (kept net) | Later kept / total (kept net) | Later vetoed net |
| --- | ---: | ---: | ---: | ---: |
| Combined | 6/8 (+$5.72) | 1/1 (+$0.54) | 4/7 (−$0.30) | +$0.67 |
| SPY only | 6/7 (+$5.72) | 1/1 (+$0.54) | 3/4 (−$0.62) | −$0.16 |
| Signed volume | 7/9 (+$5.94) | 1/1 (+$0.54) | 3/6 (−$0.62) | +$0.67 |

Every positive forecast had a usable quote outcome and KRE feature.
The three models retained the same single validation date.
All three kept groups lost money in the later archive. The filter
also removed positive later quote net from the combined and
signed-volume selections. No registration changed.

Reproduce with `frozen_confirmation.py` under
`data/quarantine/kre-opening-context/`.
