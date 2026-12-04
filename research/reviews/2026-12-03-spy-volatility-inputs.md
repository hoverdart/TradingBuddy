# Monthly SPY volatility-sizing input audit

December 3, 2026. Exploratory data coverage, before registration.

## Research question

Would varying SPY exposure using only the preceding month's observations add
value over a fixed SPY/cash mix with the same intended SPY exposure on a
development sample? Moreira and Muir use the inverse of the preceding month's
realized variance to scale their factor portfolios. Their baseline scaling
constant uses the full sample, and the paper separately examines a cap of one
on the multiplier. The TradingBuddy proposal would apply a cap of 100% to a
single SPY/cash account, with no borrowing or shorting. The cap makes the
scaling constant part of the rule because it determines when the cap binds.
[Moreira and Muir, sections I.B and II.B](https://amoreira2.github.io/alan-moreira.github.io/VolPortfolios_published.pdf)

Cederburg and coauthors distinguish weights fit after the fact from those
available to an investor at decision time and document instability in their
portfolio-combination regressions. For this proposal, determine the scaling
constant and the control's fixed exposure using development data, then lock
both before any later evaluation. Treat both accounts identically for cash
accrual, funding, settlement, and transaction costs. Measure realized
allocation separately from intended allocation if positions need rounding or
orders remain unfilled. The development interval, close definition, variance
estimator, zero-variance rule, execution policy, and account cash terms remain
unresolved. [Cederburg et al., sections 2, 4 and 5](https://www.lehigh.edu/~xuy219/research/COWY.pdf)

## Historical coverage

The calendar grid reuses the twelve first trading sessions of 2019 from the
sector feasibility audit. At each date it checks the preceding completed New
York calendar month and the session immediately before that month. Each window
contains 19 to 23 scheduled formation sessions plus its baseline close. The
execution input check starts two minutes after the scheduled open, at 9:32 a.m.
Eastern for all twelve dates. The five-second quote window includes the start
and excludes the end. These are previously examined calendar dates selected for
coverage. [2019 calendar grid](2026-12-03-sector-monthly-coverage.md)

| Input | Coverage | Observed evidence |
|---|---|---|
| Alpaca SIP daily closes | November 30, 2018 to November 29, 2019 | All 251 scheduled closes in each of the raw and split-only requests. Their close values were identical. |
| Formation windows | December 2018 through November 2019 | All 12 had every required close, including each preceding session. |
| Cash distributions | November 30, 2018 to December 31, 2019 ex-dates | All five matched the issuer's date and exact amount, including four inside the formation span. State Street supplied all five payable dates. Alpaca's records omitted them. No unit actions were returned. |
| Alpaca SIP execution inputs | January 2 to December 2, 2019 | All 12 exact 9:32 a.m. minute bars and all 12 usable first quotes in the five-second window. |

Only SIP was used for the market prices and quotes. State Street was used for
distribution reconciliation. The December 2019 ex-date was outside the final
formation window, with a January 31, 2020 payable date. This distinction matters
when an account earns a distribution before it receives spendable cash.
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars) · [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1) · [State Street SPY fund and distributions](https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy)

The daily bar timestamps are session labels. The audit establishes coverage of
Alpaca vendor closes, while verification of the primary exchange's official
closing price for SPY remains open. The distribution archives are current
historical snapshots and provide no contemporaneous first-publication times.
Historical quotes expose event times. The original local receipt times are
unknown, and a quote after the mark becomes eligible only after its own
availability time. The minute bar and quote attest to coverage of different
inputs. Any eventual fill model needs its own policy and evidence, including
costs and available size. [Alpaca bar aggregation](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated) · [Related primary-close provenance audit](2026-12-03-sector-close-auctions.md)

## Reproduction

```bash
uv run --no-sync python scripts/audit_spy_volatility_inputs.py
shasum -a 256 data/quarantine/spy-monthly-volatility-inputs-v1/coverage.json
```

The coverage receipt contains hashes for 28 local archives. Its SHA-256 is
`47ef87c977f11f51b91671e90b284d341dcf2bb46062674c1102209c6692956e`.
The collector checks the declared requests, response hashes and pagination
before rebuilding coverage. The archive stays in quarantine. No strategy
values, orders, or portfolio results were produced.
