# Sector quote spreads and whole-share funding

The year's coverage audit showed when all eleven latest quotes were
available by exchange event time. This follow-up checks how much
displayed liquidity those same snapshots offered and how much of a
$1,000 equal-weight benchmark could be allocated in whole shares. It
uses the twelve first-session dates and all five cutoffs from the
coverage audit. It makes no selections, ranks no funds and reports no
trade or portfolio outcomes.
[2019 coverage audit](2026-12-03-sector-monthly-coverage.md)

## Diagnostic rules

- Use the same latest quote at every cutoff for each passing fund.
  Report the full quoted spread in basis points relative to midpoint.
  Count locked quotes and summarize the median and nearest-rank 90th
  percentile. Ineligible quotes stay in the coverage denominator.
- Use only complete eleven-fund vectors for the equal-weight calculation.
  Start each calculation with $1,000 in settled cash and split it into
  eleven equal budgets. Divide each budget by that fund's displayed
  ask and round down to whole shares. Record the cash left and the
  funded names. Keep unused sleeve cash in cash. This is a one-time
  price and lot check without fees, positions or a fill model.
- Compare the calculated quantity with the displayed ask size in
  historical round lots using 100 shares per lot for this diagnostic.
  Retain the raw units and report a separate comparison using the raw
  count as a conservative lower bound. Alpaca's SIP display changed
  from round lots to shares in November 2025. The archive covers 2019.
  [Alpaca quote-size change](https://docs.alpaca.markets/us/v1.1/changelog/marketdata-bid-and-ask-size-display-change)

A qualifying vector uses exchange event time. Original receipt time,
routing, queue priority, commissions and actual executions remain open.

## Results

| Seconds after 9:32 a.m. Eastern | Passing quotes | Median full spread (bps) | 90th percentile (bps) | Complete vectors | Median cash left |
|---:|---:|---:|---:|---:|---:|
| 1 | 127/132 | 1.73 | 3.58 | 7 | $366.05 |
| 2 | 130/132 | 1.78 | 3.82 | 10 | $372.79 |
| 3 | 130/132 | 1.76 | 3.84 | 10 | $358.91 |
| 4 | 128/132 | 1.73 | 3.75 | 8 | $347.69 |
| 5 | 130/132 | 1.71 | 3.75 | 10 | $358.86 |

Across all 45 complete cutoff snapshots, 26 funded ten sleeves and 19
funded nine. XLY exceeded its equal sleeve budget in all 45 snapshots.
XLV exceeded it in 19. The 45 snapshots come from twelve monthly
sessions and repeat some underlying quote events. They describe the
funding constraint at these clocks.

The smallest passing bid and ask sizes were one raw lot at each cutoff.
Each affordable whole-share quantity fit within the displayed ask size
under the lot conversion. Each also fit when the raw count was treated
as individual shares. No passing quote was locked. The cash difference
comes from whole-share rounding and the independent sleeve budgets.
Future comparisons need to account for funded exposure and residual cash
before attributing a portfolio difference to fund selection.

## Reproduction

```sh
uv run --no-sync python scripts/audit_sector_spread_funding.py
uv run pytest tests/test_sector_spread_funding.py
```

The audit recomputes each prior cutoff classification and binds the full
coverage receipt and all twelve quote archives. The detailed per-symbol
result stays in ignored quarantine storage. Its SHA-256 is
`dc96162aeed54946e377d6e4f24d6b8ee1e959fed347301874ce5c39056204d0`.
