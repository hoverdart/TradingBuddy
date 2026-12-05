# C21. Weekly natural gas storage and FCG

Would a reported withdrawal of natural gas add information to a fixed
FCG price-recovery setup after the EIA storage release? A draft comparison
would require FCG's midpoint to be below its pre-release reference after
the verified EIA receipt and above that reference at a fixed later cutoff.
Both arms would use the same release dates, clock and market inputs. One
arm would require a negative published Lower 48 implied flow. The other would ignore the
flow direction. XLE and SPY would give separate energy and broad-market
context. Quote windows, freshness, spread bounds, entry, exit and costs
remain open. [Candidate ledger](../claims.yaml)

FCG holds equities. Its prospectus includes natural gas midstream
businesses and oil and gas producers that meet the index's eligibility
criteria. Nasdaq described the May 1, 2026 change as an index rename
with FUM unchanged. Any historical review would track dated methodology
changes and portfolio exposure separately from the name. The EIA
release is weekly, so the release is the unit of observation. A withdrawal
is seasonal and can be anticipated. A later study would need to address
seasonality and require timestamped expectations for any surprise claim.
[Fund prospectus](https://www.sec.gov/Archives/edgar/data/1329377/000144554626003275/etf1_fcg497k.htm) · [Nasdaq index notice](https://www.nasdaqtrader.com/TraderNews.aspx?id=fpnews2026-17)

## Verify the source before observing the market

EIA distinguishes the net change in working-gas stocks from implied
flow, which excludes reportable reclassifications. The audit keeps
both values and the JSON flags for revisions and reclassifications.
It matches the release date, reference week, prior week, Lower 48
scope, units and four reported values across the CSV and JSON. The
files are two encodings from the same publisher. Their agreement checks
edition and parsing consistency. The audit gates on the later receipt
and keeps the release label and HTTP metadata separate.
[EIA definitions](https://ir.eia.gov/ngs/notes.html) · [Revision policy](https://ir.eia.gov/ngs/revisions.html)

The December 3 release reported 3,834 Bcf for the week ending November
27 and 3,858 Bcf for the prior week. Both files reported −24 Bcf for net
change and implied flow. The two original HTTP receipts were complete
on December 5 at `22:48:57.060024 UTC`. The release label was December
3 at `15:30 UTC`, while both HTTP `Last-Modified` headers were
`14:36:43 UTC` that day. The as-of check withheld both values at the
release label. The first public delivery time remains unknown. A
second fetch returned identical source body hashes. Offline replay of
the original pair reproduced the same report byte for byte.
[EIA release page](https://ir.eia.gov/ngs/ngs.html)

The private `eia-natural-gas-storage-20261205.Ojx3HV/verified.json`
has SHA-256
`11a26c8b0a4b54365538f7b3d60992916e6bcfa2ccb855496e7fa211468ecdd8`.

```sh
uv run python scripts/audit_eia_natural_gas_storage.py \
  --archive data/quarantine/eia-natural-gas-storage-20261205.Ojx3HV \
  --release-date 2026-12-03 --week-ending 2026-11-27
```

The report page lists December 10 as the next release. The standard
time is Thursday at 10:30 a.m. Eastern, with published exceptions.
The public CSV and JSON endpoints serve the latest edition. The
receipt pilot covered one edition retrieved after its release day.
Receipt-timed visibility during the release remains unverified.
[EIA release schedule](https://ir.eia.gov/ngs/schedule.html)

## Historical quote coverage around the release label

The pilot collected separate historical IEX and SIP windows for FCG,
XLE and SPY, one minute on each side of 10:30 a.m. Eastern. December 2
was the preceding regular session and also the EIA petroleum release
day. The pilot retained it and added December 1 as the preceding full
session without either EIA release. All 18 symbol, feed and session
windows returned quote data. [December 2 petroleum release](https://www.eia.gov/petroleum/supply/weekly/) · [EIA petroleum schedule](https://www.eia.gov/petroleum/supply/weekly/schedule.php)

| Session | Feed | FCG seconds sampled before / after | FCG median spread before / after (bps) |
| --- | --- | --- | --- |
| December 3 natural gas release | IEX | 35 / 48 | 13.98 / 6.99 |
| December 3 natural gas release | SIP | 21 / 46 | 3.50 / 3.50 |
| December 2 petroleum release | IEX | 29 / 49 | 10.17 / 6.77 |
| December 2 petroleum release | SIP | 25 / 48 | 3.39 / 3.39 |
| December 1 comparison | IEX | 54 / 56 | 3.43 / 3.42 |
| December 1 comparison | SIP | 55 / 58 | 3.43 / 3.42 |

Each sampled second uses its latest unambiguous, usable quote update.
Seconds without an eligible update contribute no spread observation.
The feeds use separate historical event clocks and the original quote
receipt times are unknown. Filters and quote windows for a prospective
study remain open. The private `quotes-extended.json` report in the same
archive reproduced byte for byte and has SHA-256
`82b9e632955a0111eea7f96ed28ad2b99a39dddc9e2f0fda1a2296a504247ab7`.

## Scheduled natural gas source observation

The private Mac worker is set to request the December 10 edition at
10:31 and 10:36 a.m. Eastern. The two requests in each poll use the
public CSV and JSON endpoints and are paced separately. Each launch
can begin in its scheduled minute and keeps its own receipt archive.
The worker expects the week ending December 4 and the publisher's
10:30 a.m. Eastern release label. A stale edition stays with the poll
that returned it. The status command uses the locally published
report's timestamp and verifies its contents against the retained
HTTP receipts. Recovery can publish a complete pair left on disk by
an interruption. The recovery time is the first time that result
can appear in the report.
[EIA schedule](https://ir.eia.gov/ngs/schedule.html)

The deployed worker verified the December 3 control edition. A separate
launchd run outside the release window exited normally, and launchd
showed both December 10 triggers loaded at 7:31 and 7:36 a.m. Pacific.
Both scheduled source attempts were pending at verification. The
worker covers the publisher files. The quote worker has its own archive
and schedule.

```sh
uv run python scripts/observe_eia_natural_gas_storage.py plan
uv run python scripts/observe_eia_natural_gas_storage.py status
```

The private deployment-check report has SHA-256
`c97fadea8986ed8493d16aaee213556f2a4d272f65c31d456aade7231d5214e0`.

## Scheduled FCG, XLE and SPY quote capture

The private Mac quote worker is set to launch at 10:28 a.m. Eastern on
December 7 and December 10. It records IEX quote frames for FCG, XLE
and SPY on one connection from 10:29 through 10:40, with a ten-second
receipt grace at the end. The raw archive retains local receipt times.
The audit verifies the subscription, capture bounds and frame digest
before it reports quote coverage and spreads at the scheduled minute
boundaries. [Alpaca stream and connection limits](https://docs.alpaca.markets/us/docs/streaming-market-data)

December 7 is the nearest earlier full session available at that clock
with neither weekly EIA release and no overlapping crude-pilot IEX
subscription. The crude pilot already uses December 8 at that clock,
and the petroleum report is scheduled for December 9. Census lists
the Quarterly Financial Report on December 7 at 10:00 a.m. Eastern.
BLS lists CPI and real earnings on December 10 at 8:30 a.m. Eastern.
The FOMC statement is scheduled for December 9 at 2:00 p.m. Eastern.
These releases limit what a single matched quote window can establish.
[EIA petroleum schedule](https://www.eia.gov/petroleum/supply/weekly/schedule.php) · [Census calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [BLS calendar](https://www.bls.gov/schedule/2026/12_sched_list.htm) · [Federal Reserve calendar](https://www.federalreserve.gov/newsevents/2026-December.htm)

After the first timely verified EIA publisher receipt, the audit can
match its exact offset from the release clock on both sessions. It
projects quote coverage at that offset and one and two minutes later.
Each checkpoint uses only preceding-minute quote events received by
the cutoff. The synthetic pair kept a quote received one microsecond
late out of the matched cutoff and withheld the matched report after
the comparison archive was altered.

The transport preflight acknowledged all three quote subscriptions.
Launchd showed both triggers loaded at 7:28 a.m. Pacific, and an
off-window run exited normally. Scheduled quote capture was pending
on both dates. The private deployment-check report has SHA-256
`cbbc755a0cf8e2207ba67fb380cb9969f5c527b1289b91efd7a3465790853e7a`.

```sh
uv run python scripts/observe_eia_natural_gas_quotes.py plan
uv run python scripts/observe_eia_natural_gas_quotes.py status
```

## Draft recovery checkpoints and synthetic rehearsal

The C21 timing draft fixes three FCG IEX midpoint snapshots. It takes
the reference at the scheduled release mark, the dip check one minute
after the first timely publisher observation, and the recovery check
two minutes after that observation. Each stage uses the latest event
in its preceding minute received by the cutoff. A quote received at
the cutoff counts if its event time is earlier. If the latest event
has conflicting or unusable books, both arms withhold the setup.
[C21 timing proposal](../proposals/c21-eia-recovery-clock-v1.json)

Both arms use identical release-day quotes and require a dip strictly
below the reference followed by a midpoint strictly above it. The
conditioned arm also requires negative published implied flow. The
synthetic withdrawal case kept both setups present even though the
net stock change was positive. The same quote frames with zero or
positive implied flow passed only the ungated arm.

| Synthetic publisher observation (Eastern) | Dip checkpoint | Recovery cutoff |
| --- | --- | --- |
| 10:31:04 | 10:32:04 | 10:33:04 |
| 10:36:04 | 10:37:04 | 10:38:04 |
| 10:38:00 | 10:39:00 | 10:40:00 |

The rehearsal ran 15 cases using generated quote frames parsed by the
same receipt code used by the quote observer. A conflict at the dip
cutoff withheld both arms even with an earlier usable quote. The same
conflict one microsecond later left the dip snapshot intact. Missing,
late or crossed books withheld both arms. Equality at either price
threshold left the setup absent. A publisher observation just after
10:38 was withheld. The latest admissible cutoff is the planned end of
the quote window, so the timing draft fits the capture already loaded
on the Mac. Final quote limits, execution and registration are open.

```sh
uv run python scripts/rehearse_eia_natural_gas_recovery.py
```

Two runs produced identical reports. The private
`eia-natural-gas-recovery-20261205.2rlCR7/rehearsal.json` report has
SHA-256 `7982ef93c534e3f0a27d2c07eed2ed80872de85b12b1ee238274ead55475c682`.

## Seasonal storage and heating weather

The EIA workbook gives a five-year average stock level for each weekly
reference date. The audit subtracts two consecutive levels from the
same Lower 48 column and vintage. The resulting change describes the
seasonal stock baseline. EIA publishes implied flow separately in the
weekly release. NOAA's gas-weighted heating degree days provide another
context input. The audit uses the contiguous U.S. series, with seven
daily observations and normals on the same Saturday through Friday
dates. A missing date withholds the weekly weather total.
[EIA methodology](https://ir.eia.gov/ngs/methodology.html) · [EIA workbook](https://ir.eia.gov/ngs/ngsstats.xls) · [NOAA degree days](https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/cdus/degree_days/)

| Storage week ending | EIA five-year average stock change (Bcf) | NOAA gas-weighted heating degree days |
| --- | --- | --- |
| November 27 | −40 | 143 observed, 154 normal |
| December 4 | −96 | Weekly total withheld. December 4 was missing from the saved observations. |

The November 27 seasonal stock level of 3,738 Bcf agreed with the
December 3 release. The same report put current stocks at 3,834 Bcf
and net change at −24 Bcf, a smaller withdrawal than the 40 Bcf decline
in the seasonal stock levels. The comparison describes seasonal context.
A storage surprise assessment still requires a timestamped forecast of
the release. [EIA release page](https://ir.eia.gov/ngs/ngs.html)

The workbook and NOAA files were captured December 5. Replaying the
December 3 release clock withheld both inputs. The saved December 4
week will need a NOAA snapshot with all seven observations before it
can supply a prospective weather total. The two storage weeks use the
same 2021–2025 EIA workbook tab and the same 1981–2010 NOAA normals.
[NOAA observations](https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/daily_data/2026/UtilityGas.Heating.txt) · [NOAA normals](https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/daily_data/climatology/1981-2010/UtilityGas.Heating.txt)

```sh
uv run --with xlrd==2.0.2 python scripts/audit_eia_gas_seasonal_context.py \
  --archive data/quarantine/eia-gas-seasonal-context-20261205.yg4Q0x \
  --week-ending 2026-11-27
```

The control report reproduced byte for byte from saved receipts. In
that private archive, `control.json` has SHA-256
`644a219ce662a0233936e69ecd0b6989a6e68216446f3dc7ec19c1d40f216888`
and `pilot.json` has SHA-256
`a861b303ac3c736482a6034893496ec91489aaacf3bd243b56c2dc2335f52262`.

### Capture the seasonal context before the December 10 release

The Mac is scheduled to refresh NOAA's observed heating file on
December 8 at 1:20 p.m. Eastern, with a backup at the same time on
December 9. The backup fetches only if the primary attempt has yet to
publish complete context. Both attempts use the same archived EIA
workbook and NOAA normals. The observer requires all seven days in
the December 4 weather week, verifies both fixed references, and
records when the derived report was saved locally. A complete report
published at or after the December 10 release is ineligible as
pre-release context. [NOAA observations](https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/daily_data/2026/UtilityGas.Heating.txt) · [EIA release schedule](https://ir.eia.gov/ngs/schedule.html)

The deployed preflight reproduced the November 27 control from the
saved references and NOAA observation. Launchd showed both triggers
loaded at 10:20 a.m. Pacific. An off-window test exited normally.
Both December 4 captures were pending at verification. The private
deployment check has SHA-256
`77d6d2f4c20ac26c6cb63528e8137116ccad67e35cd3492c6d404d70fc8b86c0`.

```sh
uv run --with xlrd==2.0.2 python scripts/observe_eia_gas_seasonal_context.py status
```
