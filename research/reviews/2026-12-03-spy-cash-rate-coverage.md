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

An eventual cash-accrual model still needs a convention for weekends,
banking holidays, and stale observations. The previously registered
four-ETF study has its own cash-timing rule and bindings.
[Four-ETF protocol](../registrations/monthly-trend-v1/protocol.md)

## Every calendar day between the monthly openings

The daily check uses the latest effective EFFR date in each prior-calendar-day
ALFRED vintage, over the same fixed January 2 through December 2, 2019 interval
and the same fourteen-calendar-day lookback as the opening audit. ALFRED
describes vintages at calendar-day resolution. The earlier vintage avoids
assuming when a same-day release or revision reached an observer.
[ALFRED vintage formats](https://alfred.stlouisfed.org/help/downloaddata) · [New York Fed release and revisions](https://www.newyorkfed.org/markets/reference-rates/additional-information-about-reference-rates)

All 335 calendar days had a prior-vintage observation, including all 96
weekend days. All 335 latest observations agreed with the separately
archived New York Fed response. In the audit, those observations were
two calendar days old on 180 dates, three days old on 51 dates, four
days old on 89 dates, and five days old on 15 dates.

The 28 batch responses supplied all requested vintage columns. For
each of the twelve monthly opening dates, every observation in the
lookback matched the separately downloaded prior-day vintage. The
archived report binds the 28 batches, twelve single vintages and one
New York Fed response. The clock for accruing cash and the maximum
eligible age are still open.

```sh
uv run --no-sync python scripts/audit_spy_daily_cash_inputs.py
shasum -a 256 data/quarantine/spy-daily-cash-inputs-v1/coverage.json
```

The archived report has SHA-256
`10ac39fa584025fb5a7203dfbdb717b8e0d64018b8aa782cdf8a0b51f34e752a`.
Use `--fetch` to retrieve missing ALFRED batches after the original
opening archives are available. [Daily check](../../scripts/audit_spy_daily_cash_inputs.py)

## Reproduction

```bash
uv run --no-sync python scripts/audit_spy_cash_rate_coverage.py
shasum -a 256 data/quarantine/spy-cash-rate-coverage-v1/coverage.json
```

The receipt binds 25 archived responses. Its SHA-256 is
`5cfe87cbd3b5edac9928a33a3c3d8a69d8ed4fcf236bf9e83ed4671882d3010c`.
The `--fetch` option retrieves missing sources. This audit reports dates,
coverage, and equality checks.

## Timestamped New York Fed observations

The prospective sampler archives the New York Fed response body, its hash,
and separate UTC request and receipt times. It keeps HTTP `Date` and `Age`
headers when present. Each response requests the preceding fourteen
calendar days. If a rate changes, or disappears from a successful response
while its effective date remains within the request window, the audit records
the change at that receipt. Failed responses preserve evidence of the missed
check. An identical response preserves the original receipt for that version.
[New York Fed Markets Data API](https://markets.newyorkfed.org/static/docs/markets-api.html)

`org.tradingbuddy.spy-effr-observer-202612` is loaded for **8:50 a.m.,
9:27 a.m., and 2:45 p.m. Eastern** on the 42 weekdays from December 4, 2026
through February 1, 2027. The three times bracket the usual morning release
and afternoon revision. The schedule includes weekday holidays to observe
whether the endpoint advances. The audit checks the 39 trading sessions in
the same window as the SPY official-close sampler. For each 9:32 a.m.
Eastern cutoff it reports the newest eligible effective date, its age,
and the count of same-day responses received by the cutoff. The report
retains the actual local observation time even if a job runs late.
[New York Fed publication schedule](https://www.newyorkfed.org/markets/reference-rates/additional-information-about-reference-rates) · [SPY issuer availability audit](2026-12-03-spy-issuer-availability.md)

The December 4 manual capture at `07:55:07.601558Z` and the LaunchAgent
trial at `07:56:27.584554Z` both found December 2 as the latest effective
date. The installed audit retained the first receipt and counted two
successful responses before the first scheduled cutoff. The December 3
effective date entered the archive at `14:27:04.411232Z` on December 4
and was the selected version at 9:32 a.m. Eastern. The combined audit
binds that version to its HTTP body and archived receipt. The first
publisher timestamp, the cash convention, and account credits remain
unverified. [December 4 combined audit](2026-12-03-spy-issuer-availability.md#official-close-and-effr-at-the-same-cutoff)

```bash
uv run --no-sync python scripts/observe_spy_cash_rates.py audit
uv run --no-sync python scripts/observe_spy_cash_rates.py audit --as-of 2026-12-04T07:55:07.601558Z
```
