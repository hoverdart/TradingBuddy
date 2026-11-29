# Earlier chronological opening recipes across sectors

Register before replay. Fit each of the combined and signed-volume
recipes independently for XLV, XLK, and XLE over September 2018–
September 2020. Use SPY as the only market context, the frozen
one-share stop-aware label, within-sector training normalization,
and penalty 10. Keep the sector spreads from the original eligible
group and 5 bps per side additional slippage. Score the immediately
following calendar block through September 29, 2022 without updates.

Use positive expected net to attempt. Compare with uniform
always-attempt and cash on each identical label-eligible sample.
For a sector/recipe to advance, require positive one-share net,
more net per date than always-attempt, and at least 20 fills.
Keep all three sectors and both recipes in the results. The
2020–2022 XLF refits are already recorded as the reference for
the fourth eligible member. This screen does not mix feeds or
repair missing bars. Keep forward and original holdout data out.

If any screen passes, replay its existing attempts in the
original whole-share $1,000 portfolio and compare against cash
and always attempt on the same feature-and-label-eligible dates.
Require positive net, a lead over always attempt per trade,
at least 20 closes, and no terminal halt or unresolved exit.
The portfolio uses the same sector costs as the screen.

| Sector | Combined fills and net | Signed-volume fills and net | Always-attempt net |
|---|---:|---:|---:|
| XLV | 50 / −$17.37 | 47 / −$14.02 | −$130.69 |
| XLK | 15 / +$0.48 | 21 / −$0.66 | −$173.23 |
| XLE | 27 / −$9.00 | 31 / −$10.23 | −$107.22 |

Each recipe scored 498 XLV dates and 499 dates for each of the
other sectors. The always-attempt controls agreed within each
sector. Combined XLK was the only positive result, with 15
fills against a 20-fill floor. The six-model gate evaluation
admitted none to portfolio replay. The separate XLF refit also
failed its 2020–2022 portfolio requirements.

Reproduce with
`uv run --no-sync python data/v1-earlier-sector-chronological-models/screen.py`
and then run `advance.py` in the same directory.

## Activity-matched reference

Register before computing. For each of the six recipes, compare
the observed one-share net against 10,000 uniformly drawn
schedules with the same number of attempts in each ISO week.
Use its existing comparable dates and labels, the established
seed 20261128, and include zero for no fill. Report exact mean,
central 95% interval and the share of schedules at least as good.
These reference distributions use retrospective activity counts.

For combined XLK, 37.04% of matched schedules equaled or beat
the observed +$0.48. Its matched expectation was −$1.23 and
the central 95% interval was −$10.50 to +$9.19. Across all six
tests, the share matching or beating each model ranged from
17.92% to 92.62%. None of the observed results fell outside
its respective central 95% interval. This audit does not change
any advancement decision.

Reproduce with
`uv run --no-sync python data/v1-earlier-sector-chronological-models/matched.py`.

## Chronological intercept correction

Register before computing. For each sector and recipe separately,
keep the original coefficients and score. Add the expanding mean
of prior scored sessions' realized one-share net minus their
original score, with no correction at the first decision. Reveal
each outcome after the session and update only for subsequent
decisions. Include zero outcomes on no fills. The correction uses
the simulated always-attempt labels as observations even on
sessions the model skipped. Apply the same positive-score gate,
cash and always-attempt controls, costs, and 20-fill floor.

| Sector | Corrected combined fills / net | Corrected signed-volume fills / net |
|---|---:|---:|
| XLV | 22 / −$8.08 | 24 / −$7.40 |
| XLK | 3 / −$1.39 | 5 / −$0.53 |
| XLE | 35 / −$5.07 | 38 / −$7.19 |

The correction reduced losses in five of six cases. The only
original gain, combined XLK, turned negative. None passed
the screen. Reproduce with
`uv run --no-sync python data/v1-earlier-sector-chronological-models/online_intercept.py`.
