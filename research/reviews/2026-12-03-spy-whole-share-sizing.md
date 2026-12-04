# Whole-share sizing for the monthly SPY cash comparison

December 3, 2026. The inputs are the first SIP quotes in the five seconds
beginning at 9:32 a.m. Eastern on the twelve previously examined 2019
opening dates. Each of the twelve quotes was usable. The diagnostic uses
$1,000 from the v0 implementation plan and $100,000 from the separate
monthly ETF protocol as reference budgets. Both checks start with fully
settled cash, use the displayed ask,
round quantities down to whole shares, and exclude fees.
[SPY input audit](2026-12-03-spy-volatility-inputs.md) · [v0 implementation plan](../../TradingBuddy_Implementation_Plan.md#01-v0-scope-card-phases-02-only) · [Monthly ETF protocol](../registrations/monthly-trend-v1/protocol.md)

## Observed sizing constraints

| Measure | $1,000 reference budget | $100,000 reference budget |
|---|---:|---:|
| One-share change in SPY allocation | 24.652–31.433 percentage points | 0.24652–0.31433 percentage points |
| Maximum whole shares affordable | 3–4 | 318–405 |
| Quoted ask size covers all affordable shares | 12 of 12 dates | 7 of 12 dates |
| Lowest full-budget allocation supported by the displayed ask and whole-share sizing | 81.039% | 30.491% |

For a $1,000 account, rounding down to whole shares left $13.92 to
$189.61 in cash even when the requested allocation was 100%. A variable
allocation and its fixed control can request different weights and still
land on the same share count. The comparison needs to retain requested
and representable exposure for both arms before attributing a difference
to the timing rule.

For a $100,000 account, even the finer whole-share steps can exceed the
displayed size at the selected price when buying from cash. On November 1,
the $304.91 ask showed one round lot, or 100 shares. The budget could
fund 327 shares at that price, while the displayed size covered an initial
30.491% allocation. The historical size field uses round lots. This
calculation uses the size displayed in one quote and leaves additional
liquidity, slippage, partial fills, and original receipt times unresolved.
[Alpaca historical quote schema](https://docs.alpaca.markets/us/reference/stockquotesingle-1) · [2019 quote-size convention](2026-12-03-sector-spread-and-funding.md)

The comparison still needs an agreed allocation policy and treatment of
partial fills. The two reference balances describe sizing feasibility.
They leave the research account size and rebalance rules open.

## Reproduction

```bash
uv run --no-sync python scripts/audit_spy_whole_share_sizing.py
shasum -a 256 data/quarantine/spy-monthly-volatility-inputs-v1/whole-share-sizing.json
```

The receipt is bound to the earlier SPY input audit and rechecks all
twelve quote archive hashes. Its SHA-256 is
`4f90b2bc0b22ed8c52def19fc44b410ac8c61764f61a694c1f0262a4f2412adf`.
