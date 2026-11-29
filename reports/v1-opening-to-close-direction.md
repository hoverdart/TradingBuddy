# Opening-to-close directional diagnostic

Register before computing. Use the exact eligible dates from the
examined late-day screen. Compare 15:30 to 15:55 close-to-close moves
for SPY and XLF on positive versus nonpositive SPY mornings. Require
both marks in each instrument to be causally available. Report mean
moves in basis points and the difference between the groups. This is
an uncosted directional diagnostic on examined dates, without a claim
of executable fills. The forward window and holdout are excluded.

## Results

Mean move in basis points over the final observed 25 minutes.

| Instrument | Split | Positive morning | Nonpositive morning | Difference |
|---|---|---:|---:|---:|
| XLF | Exploration | −1.29 | +1.87 | −3.16 |
| XLF | Validation | −0.78 | −2.15 | +1.36 |
| SPY | Exploration | +0.22 | +1.72 | −1.50 |
| SPY | Validation | +3.69 | −0.68 | +4.38 |

All 410 eligible dates had both instruments' required marks.
The relative effect flipped sign between splits for both symbols.
XLF's absolute move following positive mornings was negative in both
splits even before modeled costs. Reproduce with
`uv run --no-sync python data/v1-opening-to-close-momentum/direction.py`.

## Scheduled-close diagnostic

Register before computing. Repeat the directional comparison to
the scheduled 16:00 close, using the same opening signal and requiring
15:30, 15:55 and 16:00 marks in both ETFs on a common set of dates.
Report the 25- and 30-minute comparisons on that set. The longer
window matches the endpoint in Gao et al.'s directional hypothesis.
It is a price-mark diagnostic outside the 15:55 strategy exit.
[Gao et al., Market intraday momentum](https://doi.org/10.1016/j.jfineco.2018.05.009)

All 410 dates also had the scheduled closing mark. The table shows
the positive-morning group minus the nonpositive-morning group,
in basis points.

| Instrument | Split | Through 15:55 | Through 16:00 |
|---|---|---:|---:|
| XLF | Exploration | −3.16 | −4.19 |
| XLF | Validation | +1.36 | −0.22 |
| SPY | Exploration | −1.50 | −2.33 |
| SPY | Validation | +4.38 | +1.10 |

At the scheduled close there was no consistent positive spread in
SPY. XLF lagged in both splits. The extra five minutes therefore
did not account for the failure of the local momentum screen.

Reproduce with
`uv run --no-sync python data/v1-opening-to-close-momentum/scheduled_close.py`.

## Earlier chronological directional test

Register before computing. Use the 2022–2024 Phase 2 XLF and SPY
archives. Form the same positive-SPY-morning groups from the previous
regular close and the 10:00 price, and use full target sessions with
all shared marks available on time. Report the 15:30–15:55 and
15:30–16:00 mean moves in both cohorts. SPY's scheduled close is
the primary comparison to the study discussed above.

All 496 scored dates had shared marks. Of those, 289 had positive
SPY mornings. Values below are positive-morning minus nonpositive-
morning mean moves, in basis points.

| Instrument | Through 15:55 | Through 16:00 |
|---|---:|---:|
| SPY | +3.58 | +3.06 |
| XLF | +3.55 | +2.98 |

The positive-morning groups rose just 1.56 bps in SPY and 1.63 bps
in XLF on average through 16:00. The earlier directional
relationship was positive. It varied across the recent splits and
its small absolute size leaves profitability after costs unproven.
Reproduce with
`uv run --no-sync python data/v1-opening-to-close-momentum/earlier_direction.py`.
