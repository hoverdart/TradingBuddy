# C22. Advance retail sales and XLY opening recovery

Does an advance estimate of positive, accelerating retail and food
services sales excluding motor vehicle and parts dealers add information
to a fixed XLY opening recovery setup? The proposed condition compares
the current monthly change with zero and with the preliminary prior-month
change printed in the same edition. Both arms would use the same release
dates, source requirement, opening setup and observation clock. One arm
would apply the sales condition. SPY would supply separate market context.
The opening rule, execution assumptions and study dates remain open.
[Candidate ledger](../claims.yaml)

The Census figures are seasonally adjusted nominal sales estimates.
They cover firms with paid employees under the post-April 2025 survey
definition. Positive growth can reflect prices as well as volumes. The
fund was chosen for its consumer discretionary mandate, which includes
retailers, automobiles and several other industries. The Census aggregate
covers a different set of firms. A comparison with market expectations
would require a timestamped forecast of the release.
[Census methodology](https://www.census.gov/retail/marts/how_surveys_are_collected.html) · [State Street XLY fund description](https://www.ssga.com/us/en/individual/etfs/state-street-consumer-discretionary-select-sector-spdr-etf-xly)

## Check the values printed in each edition

The audit uses the Census release calendar and the archived PDFs for
every data month from January through September 2026. It checks each
PDF's period and Eastern release clock and retains its report number.
Table 2 supplies the current and prior month-over-month changes. The audit checks the
year-over-year comparison columns before extracting the monthly values,
then verifies the headline monthly change against the cover. It keeps
the ex-auto row separate from the headline, the ex-gas row and the row
that excludes both vehicles and gas.
[Census calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [Historical advance releases](https://www.census.gov/retail/marts/historic_releases.html)

All nine dated editions verified. October was available through the
rolling sales page and PDF. The retained copy matched the October
data period, November 17 release label and headline on the sales
page. Among the nine adjacent month pairs, four later editions printed
a different prior-month ex-auto change. For example, October's edition
put September at +1.1% after the September edition had reported +0.9%.
June's headline was +0.2%, while the ex-auto row was −0.2%.
[June edition](https://www2.census.gov/retail/releases/historical/marts/adv2606.pdf) · [September edition](https://www2.census.gov/retail/releases/historical/marts/adv2609.pdf) · [Census rolling sales page](https://www.census.gov/retail/sales.html)

An annual revision landed between the August and September data
editions. The September PDF identifies the September 28 revision and
reports changes based on the revised series. Pairing a new estimate
with a stale prior-month value would cross those vintages. The audit
keeps each edition's numbers and retains revisions as separate records.
The original delivery time for every retrospective edition remains
unknown. The local HTTP receipts were collected December 5 and do not
establish intraday availability on the original release dates.
[Annual revision notice](https://www.census.gov/retail/mrts/historic_releases.html)

The calendar lists November data for December 16 at 8:30 a.m. Eastern.
Census has inventories and sales at 10:00 a.m. that morning, and BLS
has employer compensation costs at the same 10:00 a.m. mark. A later
opening study will need to account for these overlapping release-day
events. The next edition's local receipt and the XLY market inputs
remain unverified.
[Census release calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [BLS December calendar](https://www.bls.gov/schedule/2026/12_sched_list.htm)

```sh
uv run python scripts/audit_marts_vintages.py \
  --archive data/quarantine/census-marts-20261205.m0NCBy
```

The private `census-marts-20261205.m0NCBy/verified.json` report reproduced
byte for byte. A fresh capture agreed on all ten PDF body hashes. The
verified report has SHA-256
`c9701c40f3f26a0cf1523868e4a40a6e0e7fc0034f92f54dcf0ff3f6e8e591e8`.

## Capture the December 16 publisher receipts

The Mac collector is loaded for December 16 at 8:31 and 8:36 a.m.
Eastern (13:31 and 13:36 UTC). Each attempt has a one-minute launch
window and a two-minute receipt deadline measured from its scheduled
start. Each attempt retains the Census sales page and rolling PDF with
their HTTP status, source bytes, hashes and local receipt times. The
parser requires the November reference month, December 16 release label
and clock, a matching headline across the two pages, and Table 2's
advance and preliminary monthly ex-auto columns. This catches a rolling
endpoint that still serves October or disagrees with the sales page.
[Census release calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html)

The derived report has its own availability timestamp. As-of replay
withholds its contents until that time and checks the archived receipts
again before returning it. Recovery can verify an already captured pair
and records the actual recovery publication time. An attempt that misses
its deadline remains visible as such. Late verification supplies source
evidence, with the delay preserved for any future eligibility check.

The deployed preflight fetched both public endpoints on December 5 and
verified the October control, release `CB26-181`. The derived report
became available at `2026-12-05T23:35:58.613895+00:00`. Its SHA-256 is
`bbf85d9e43fed7556219d117270d8ffc2b0a1d5c8b6f03a09878fe7f3fd4e43b`.
The installed job reported both calendar triggers and exited successfully
when started before the window. Both scheduled attempts remain pending.
The C22 opening cutoff and XLY market evidence remain open.

```sh
uv run python scripts/observe_marts_release.py status
```

## Collect the XLY and SPY opening inputs

One IEX connection is scheduled to start December 16 at 9:29 a.m.
Eastern (14:29 UTC). It will retain XLY and SPY quotes, original minute
bars, and bar updates for the existing 45-minute opening research
window, 9:30 to 10:15 a.m. Eastern. A 45-second receipt allowance covers
late bar updates after the final minute closes. The connection is due to
finish before the 10:28 a.m. EIA collector launch. The two 10:00 a.m.
economic releases fall inside the retained window and remain competing
events for any future C22 analysis. [NYSE core trading hours](https://www.nyse.com/trade/hours-calendars) · [Alpaca IEX data and bar updates](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data) · [Alpaca connection limits](https://docs.alpaca.markets/us/docs/streaming-market-data)

The collector saves the clock and raw bytes of each received frame. The
post-capture audit checks subscription and frame integrity and reports
quote counts and minute-bar coverage for each symbol. It preserves gaps
and unresolved revisions. The 45-minute window is for collection. The
C22 decision time, strategy and associated market evidence remain open.

The deployed December 5 preflight verified Alpaca's acknowledgement of
both symbols on all three channels. Its coverage report became available
at `2026-12-05T23:40:34.836052+00:00`, with SHA-256
`686ce7b3541c61f9be81dc08946b2ca5ea09bbb1b6df76851dcb123fb61108a0`.
The Mac showed the future trigger and the worker exited cleanly outside
its capture window. Opening coverage on December 16 remains pending.

```sh
uv run python scripts/observe_marts_opening.py status
```

## Reconstruct input availability after the opening capture

A read-only job is scheduled for December 16 at 10:22 a.m. Eastern
(15:22 UTC), after the IEX capture and its receipt allowance. It joins
the two saved archives and checks their hashes. The Census section lists
which verified observations were available at the NYSE open. It carries
later observations into a minute boundary only after their recorded
local publication. If two available copies disagree on the current or
preliminary prior ex-auto change, the report exposes the disagreement
and retains both copies.

After the IEX coverage report becomes available, the reader reconstructs
what had arrived at each of the 45 completed minute boundaries. Each row
shows two-sided quote availability, observed spreads where available,
and completed-bar gaps for XLY and SPY. The report attaches the two
10:00 a.m. scheduled releases to that boundary and the minutes that
follow. The calendar marks describe scheduled times. The C22 decision
cutoff remains unresolved.
[Census release calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [BLS December release calendar](https://www.bls.gov/schedule/2026/12_sched_list.htm)

The synthetic check withheld the market reconstruction until its
publication marker, admitted a quote received exactly at the first
minute boundary, and kept a bar received one microsecond later out of
that boundary. Conflicting Census copies became visible at different
times, and corrupting the IEX tape withheld the minute report while the
verified Census opening evidence remained readable. All nine targeted
tests passed in the Mac runtime. Launchd loaded the future trigger and
exited cleanly outside its window. The scheduled readout remains pending.
The private deployment receipt has SHA-256
`b57c82e80941aec0d3544bab21c64d84a3c4e0184570d638b155bc8396110689`.

```sh
uv run python scripts/audit_marts_opening_inputs.py status
```
