# Prospective robust quote model

Registered November 28, 2026 before the first session in the
existing November 30–June 1 forward window. Evaluate the frozen
472-example earlier-only Huber fit as a separate one-share,
fixed-clock quote research candidate. The registered opening
models and their account simulations are unchanged.

Use the ten original opening features on XLF and SPY, with the
strictly positive predicted net threshold and no refits. The prior
close must come from the preceding exchange session inside this
window, so the first date has no feature row. Skip shortened
sessions for the quote comparison. Compare with cash and the
unconditional one-share entry on the same quote-covered dates.
Use the 250 ms execution quotes and the registered 2 and 5 bps
additional slippage per side. Wait until the window ends to
compute scores or outcomes.

Classify fewer than 20 selected dates with usable prices as
inconclusive. Otherwise require positive net and higher net
per selected date than the unconditional comparison at both
costs. Even a passing result describes a quote benchmark.
Actual fills and portfolio risk require separate evidence.

The frozen fit SHA-256 is
`ef1114d83db9c32e395bf9beec81690fc3912a6ab8f9481d008f4136a15374f5`.

## Deployment and verification

The separate local job `org.tradingbuddy.forward-huber-quote`
runs at 3:55 p.m. Pacific and on login. After the final close and
the benchmark publication, it writes
`data/v1-forward-huber-quote/result.json` in the private deployment.
The output binds the fit, benchmark, and source bar checksums.
The pre-window job exited 0 without producing any outcome.

The deployed feature implementation exactly reproduced all 40
historical September–November forecasts. Synthetic checks passed
for the 19/20 coverage boundary, a positive comparison, zero net,
and a tie with the unconditional control. Both Ruff checks and
all 88 repository tests passed.

An isolated full-calendar rehearsal verified that no price-reader
runs before the end boundary or before benchmark publication. With
synthetic outcomes it scored 124 eligible dates and rejected a
positive model result that tied unconditional entry. Repeating the
run produced a byte-identical report. Changing one byte of the fit
caused rejection. No forward prices were read during the rehearsal.

The final result also lists shortened sessions and every excluded
full session, with separate reasons for unavailable XLF features,
SPY features, and usable 250 ms quotes. A synthetic full-calendar
run verified that all overlapping exclusion reasons are recorded
while the covered-date count counts each session once. The fit,
selection rule, and comparison gate were unchanged. The deployed
evaluator was verified before the window, and all 88 tests passed.

## Signal-count scenarios

Use only the saved historical eligibility and selection flags.
Consider the three windows separately and pooled. Assume 124
eligible forward dates, the maximum after the first session and
the shortened session are excluded. Compute the chance of at
least 20 selections from independent dates and from independently
sampled circular five-date blocks plus a four-date block. Form
blocks within each historical window even in the pooled scenario.
This is a frequency sensitivity, with no profitability forecast.

| Historical frequency | Selections / eligible | Expected selections | Independent dates reach 20 | Five-date blocks reach 20 |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 38 / 319 | 14.77 | 9.84% | 10.45% |
| Validation | 3 / 78 | 4.77 | <0.001% | <0.001% |
| September–November | 8 / 40 | 24.80 | 88.52% | 81.84% |
| Pooled | 49 / 437 | 13.90 | 6.09% | 7.90% |

The assumed historical frequency mattered more than whether
nearby dates were sampled together. These scenarios assume
maximum eligibility. Missing features or unavailable quotes
can reduce the number of opportunities. The registered horizon
and 20-selection minimum remain in effect. Reproduce with
`signal_count.py` in the earlier-calendar quote experiment directory.
