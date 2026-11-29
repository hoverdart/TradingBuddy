# Displayed-price benchmark for macro opening signals

Compare the frozen historical classifications for a steepening Treasury
curve, rising VIX, and VIX9D above VIX with the existing full-calendar
SIP quote benchmark. Use every signal and control date with paired quotes
at the recorded 250 ms delay, even if the original resting limit missed.
The benchmark buys at the displayed 10:02 ask and sells at the 15:55
bid, with the existing sell fee. Report zero, two and five basis points
of additional slippage per side. Keep each signal's original comparison.

This is historical mark-to-mark research. Require positive net and
higher net per date than the comparison in both windows even at zero
added slippage before pursuing this execution approach. The original
resting orders and forward protocols retain their existing caps.

| Rule | Window | Signal quote coverage | Control quote coverage | Signal net, displayed | Signal net, +2 bps | Signal net, +5 bps | Displayed net per date, signal / control |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Yield steepening | Exploration | 127/133 | 181/184 | −$4.27 | −$6.85 | −$10.73 | −$0.034 / +$0.001 |
| Yield steepening | Validation | 23/25 | 52/54 | −$3.72 | −$4.19 | −$4.90 | −$0.162 / +$0.004 |
| Rising VIX | Exploration | 53/55 | 53/55 | +$3.68 | +$2.60 | +$0.98 | +$0.069 / −$0.024 |
| Rising VIX | Validation | 10/10 | 24/26 | −$1.61 | −$1.82 | −$2.12 | −$0.161 / −$0.031 |
| Inverted volatility curve | Exploration | 19/20 | 87/90 | +$6.32 | +$5.96 | +$5.41 | +$0.333 / −$0.045 |
| Inverted volatility curve | Validation | 7/7 | 28/30 | −$0.57 | −$0.71 | −$0.92 | −$0.081 / −$0.052 |

Neither volatility rule replicated its exploration gain in validation.
Yield steepening lagged in both windows. All three rules failed the
gate even before added slippage. Displayed quotes provide a price
benchmark and leave trade routing and fill probability unmeasured.

Reproduce with `uv run python data/v1-macro-opening-quote-benchmark/check.py`.
See the [quote archive protocol](v1-opening-calendar-quote-execution.md).

## Later historical volatility check

Keep the two volatility rules, quote timestamp and cost stresses
fixed for the existing September–November archive. Use the prior
one or two exchange sessions within this archive, as in the first
screen. Require full sessions, the original XLF and SPY opening
condition, and a paired quote. The Treasury input used in the
first benchmark ends in May for the two-year series and is outside
this check. The later archive was already used in other research.

| Later rule | Quote-covered signal dates | Displayed net | Net +2 bps | Net +5 bps | Displayed net per date, signal / control |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rising VIX | 7/7 | −$2.38 | −$2.54 | −$2.77 | −$0.3400 / +$0.1975 |
| Inverted volatility curve | 5/5 | −$1.53 | −$1.64 | −$1.81 | −$0.3060 / −$0.0100 |

Both volatility rules lost money and trailed their comparisons even
at the displayed marks. All 11 opening-aligned dates had usable
quotes. The result extends the validation failure to another small,
already examined historical archive. Reproduce with
`uv run python data/v1-macro-opening-quote-benchmark/later_volatility.py`.

## Later historical Treasury check

Extend the same FRED H.15 series through November 27 and rerun the
unchanged three- and four-session lag comparison in the same later
archive. Use the original Treasury rule's XLF-only price eligibility.
Require exact dates for both maturities. Benchmark matched dates at
the same 250 ms quotes and cost scenarios. The extended file is a
current vintage and does not establish historical correction timing.

| Later Treasury cohort | Quote coverage | Displayed net | Net +2 bps | Net +5 bps | Displayed net per date |
| --- | ---: | ---: | ---: | ---: | ---: |
| Steepened | 16/16 | +$0.32 | −$0.04 | −$0.58 | +$0.0200 |
| Flat or flattened | 17/17 | −$1.79 | −$2.17 | −$2.75 | −$0.1053 |

The later signal led its comparison but retained a positive total
only before added slippage. The earlier exploration and validation
quote results were negative. This later historical check does not
meet the evidence needed to advance the rule.

Reproduce with
`uv run python data/v1-macro-opening-quote-benchmark/later_yields.py`.
[FRED H.15 Treasury series](https://fred.stlouisfed.org/graph/?id=DGS2%2CDGS5%2CDGS10)

## Same-week quote controls

Keep the original research windows and the zero-added-slippage quote
marks. Within each ISO week, compare the signal dates against the
mean of the eligible non-signal dates. Include a week only when both
groups have usable quote pairs. Weight control means by how many
signal dates they represent. Report retained signal coverage and
the net difference. The diagnostic does not change any signal.

| Rule | Window | Matched weeks | Retained signal dates | Signal net | Matched control net |
| --- | --- | ---: | ---: | ---: | ---: |
| Yield steepening | Exploration | 62 | 124/127 | −$4.37 | −$5.69 |
| Yield steepening | Validation | 14 | 23/23 | −$3.72 | −$1.34 |
| Rising VIX | Exploration | 23 | 28/53 | −$1.86 | −$1.50 |
| Rising VIX | Validation | 5 | 6/10 | −$0.14 | −$1.29 |
| Volatility curve inversion | Exploration | 4 | 4/19 | +$0.26 | −$1.56 |
| Volatility curve inversion | Validation | 4 | 6/7 | −$0.22 | −$2.12 |

The inversion subset beat the matched comparison in both windows,
but validation still lost money and the matched exploration sample
retained four dates. No rule produced positive matched net in both
windows. Differences from the full-sample benchmark reflect both
coverage and the new comparison.

Reproduce with
`uv run python data/v1-macro-opening-quote-benchmark/weekly_controls.py`.
