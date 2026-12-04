# Matching invested dollars under whole-share constraints

The equal-weight check left roughly a third of the initial cash uninvested.
Comparing that benchmark with a three-fund basket could therefore compare
different invested amounts before it says anything about selection. Use the
same complete historical quote snapshots to measure whether an equal-weight
control could match the invested dollars under whole-share constraints.
[Spread and funding audit](2026-12-03-sector-spread-and-funding.md)

## Diagnostic fixed before computation

For each complete quote snapshot, enumerate every unordered three-fund
subset. Give each sleeve one third of $1,000, calculate the largest
affordable whole-share quantity at the archived ask, and check displayed depth.
Use the hypothetical purchase cost as the target for the corresponding
eleven-fund control. These are arithmetic checks on quotes. They carry
no positions or cash from one snapshot to another.

For the matched control, give each fund one eleventh of the target.
Permit either rounding down or rounding up to the next whole share when
that amount is supported by demonstrated ask depth. From those vectors,
choose the one that puts the most dollars into the eleven funds without
exceeding the target. Break ties by the smallest sum of absolute
sleeve-dollar errors, then by the sorted set of rounded-up tickers.
Measure the leftover funding gap and deviations from equal weights.
The strictly rounded-down comparator and a fractional arithmetic
reference establish the effects of rounding on the same targets.

Enumerating every subset keeps the calculation independent of any
ranking or selection rule. All five clocks come from the original
coverage audit. Snapshots from the same date can repeat quotes.
Original receipt time, fees, fill behavior, settlement and future
exposure paths remain outside this diagnostic.

## Results

The 45 complete quote snapshots produced 7,425 arithmetic comparisons.
All three-fund targets and matched-control quantities fit the displayed
ask depth under the historical lot convention. The fractional reference
could represent the target amount in every comparison.

| Whole-share control | Median invested-dollar gap | 90th percentile gap | Exact dollar matches | Funded all eleven |
|---|---:|---:|---:|---:|
| Round each sleeve down | $359.02 | — | — | — |
| Minimize funding gap | $0.10 | $0.39 | 418 | 1,017 |
| Require one share per sleeve, then minimize gap | $1.02 | $5.28 | 61 | 7,425 |

The last row is a follow-up with the same rounding menu and budget. It
requires each name to receive at least one share before minimizing the
funding gap. Every case had a feasible vector. The largest cash gap was
$30.11 with that requirement, compared with $2.04 when a sleeve could
be empty.

For each basket, divide the largest sleeve-dollar deviation by its
equal-sleeve target. The median of that ratio was 100% when matching
dollars alone and 52.95% when every sleeve received a share. A control
can match invested dollars to within a few dollars while carrying
different sector exposures. A later evaluation needs to report both
exposure measures and select its control before evaluating the strategy.

The fractional precision follow-up represented every matched budget on
the cent grid and stayed below one cent of sleeve error. It also verified
the current fractionable-asset flags separately from the historical quote
arithmetic. [Fractional sizing audit](2026-12-03-sector-fractional-funding.md)

## Reproduction

```sh
uv run --no-sync python scripts/audit_sector_exposure_matching.py
uv run pytest tests/test_sector_exposure_matching.py tests/test_sector_spread_funding.py
```

The audit verifies eligibility against the original coverage receipt.
An exhaustive small-portfolio oracle checks the optimized whole-share
search and its tie rules. Detailed integer-unit comparisons are retained
in ignored quarantine storage with SHA-256
`0908a3f00aad9a3d0eecbc24aa475a2c28abb0adb0aac83a31c488c0c4231731`.
