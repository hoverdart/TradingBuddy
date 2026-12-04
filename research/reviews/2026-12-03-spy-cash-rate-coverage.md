# EFFR vintage coverage for the monthly SPY cash comparison

December 3, 2026. Input coverage on the previously examined twelve
first trading sessions of 2019.

## What the source can establish

The effective federal funds rate (EFFR) measures overnight unsecured
funding transactions among qualifying institutions. The New York Fed
normally publishes the prior business day's rate around 9:00 a.m. Eastern.
Eligible same-day revisions are generally published around 2:30 p.m.
Eastern. The effective date identifies the overnight market observation.
Publication time determines when that rate can enter a replay.
[New York Fed EFFR](https://www.newyorkfed.org/markets/reference-rates/effr) · [Publication and revisions](https://www.newyorkfed.org/markets/reference-rates/additional-information-about-reference-rates)

ALFRED supplies calendar-date vintages of the series. For each 9:32 a.m.
Eastern diagnostic, this audit archives the prior calendar date's vintage
and the decision date's vintage. Both requests cover the preceding fourteen
calendar days. The prior-date vintage is the conservative date-based input
for the opening check. The same-date vintage helps identify a newer
observation that may have been available intraday. A date stamp leaves its
precise availability at 9:32 and the order of any same-day revisions
unresolved. [ALFRED EFFR series](https://alfred.stlouisfed.org/series?seid=EFFR) · [ALFRED vintage format](https://alfred.stlouisfed.org/help/downloaddata)

## Observed coverage

- **12 of 12** prior-date vintages contained an EFFR observation. Their
  newest effective dates were two to five calendar days before the opening
  diagnostics.
- **12 of 12** decision-date vintages added one later effective date. On
  January 2, for example, the January 1 vintage ended on December 28. The
  January 2 vintage added December 31. No overlapping value changed
  between each pair of retrieved vintages.
- The latest observation in each of the 24 vintages agreed exactly with
  the current New York Fed response. That response contained 239 effective
  dates from December 19, 2018 through December 2, 2019, with no revision
  markers.

## Implication for the comparison

EFFR is a candidate research benchmark. A broker cash leg also needs the
account's enrollment, credited rate, eligible settled balances and the
dates credits actually become usable. Alpaca's Broker API sweep
documentation describes eligibility and a variable program rate, with
daily accrual and monthly credit. Those are product-level terms. The
project account's terms and credits remain unresolved. Either eventual
cash convention would apply equally to the variable-exposure and fixed
SPY/cash arms. [Alpaca Broker API sweep documentation](https://docs.alpaca.markets/us/docs/fdic-sweep-program)

The 2019 audit checks monthly opening inputs. A cash-accrual model would
also need evidence for every interval over which it uses a rate, with
explicit treatment of weekends, banking holidays, and stale observations.
The previously registered four-ETF study has its own cash-timing rule and
bindings. [Four-ETF protocol](../registrations/monthly-trend-v1/protocol.md)

## Reproduction

```bash
uv run --no-sync python scripts/audit_spy_cash_rate_coverage.py
shasum -a 256 data/quarantine/spy-cash-rate-coverage-v1/coverage.json
```

The receipt binds 25 archived responses. Its SHA-256 is
`5cfe87cbd3b5edac9928a33a3c3d8a69d8ed4fcf236bf9e83ed4671882d3010c`.
The `--fetch` option retrieves missing sources. This audit reports dates,
coverage, and equality checks.
