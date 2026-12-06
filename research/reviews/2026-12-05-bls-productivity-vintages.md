# C25. Productivity revisions, unit labor costs and IWM

Does a downward revision to nonfarm business productivity paired with
an upward revision to unit labor costs help filter an IWM opening
recovery? Both arms would use the same opening setup and release days.
The comparison uses each quarter's scheduled preliminary and second
estimate. IWM tracks U.S. small-capitalization equities, a broad proxy
for domestic businesses. The nonfarm business aggregate spans a wider
population and says little about the labor cost exposure of IWM's
individual holdings. SPY would provide separate market context.
The opening rule, decision cutoff, costs and dates remain open.
[Candidate ledger](../claims.yaml) · [IWM prospectus](https://www.ishares.com/us/literature/summary-prospectus/sp-ishares-russell-2000-etf-3-31.pdf)

Unit labor costs measure hourly compensation relative to output per
hour. Productivity and unit labor costs are therefore related inputs.
Keeping nominal hourly compensation, output and hours worked alongside
them helps explain which components were revised. A revision compares
two publisher estimates and does not measure what market participants
expected. [BLS technical notes](https://www.bls.gov/news.release/prod2.tn.htm)

## Match the original editions

The audit verified nine Department of Labor PDFs for the five
reference quarters on the 2026 BLS release calendar. Four quarters
had both editions. The embargo date, quarter, release type and
seasonally adjusted annualized basis matched the expected calendar
entry. Cover values corroborated the Table A1 nonfarm business row.
For all four pairs, the revised report's current-quarter Table B1
matched the new Table A1 values and the independently archived
preliminary row. The January Q3 2025 releases followed a federal
funding lapse. Original release-day receipt times are unavailable for
the historical sample.
[BLS release calendar](https://www.bls.gov/productivity/schedule-releases.htm) · [BLS release archive](https://www.bls.gov/bls/news-release/prod.htm) · [January revised release](https://www.dol.gov/newsroom/economicdata/prod2_01292026.pdf)

| Reference quarter | Productivity % | Hourly compensation % | Unit labor costs % |
| --- | ---: | ---: | ---: |
| 2025 Q3 | 4.9 → 4.9 | 2.9 → 2.9 | −1.9 → −1.9 |
| 2025 Q4 | 2.8 → 1.8 | 5.7 → 6.3 | 2.8 → 4.4 |
| 2026 Q1 | 0.8 → 0.3 | 3.1 → 2.1 | 2.3 → 1.8 |
| 2026 Q2 | 1.4 → 1.4 | 2.7 → 2.6 | 1.3 → 1.2 |
| 2026 Q3 | 3.6 → pending | 2.9 → pending | −0.7 → pending |

The November preliminary report also applied the September 30
national accounts update to earlier periods. Its separate Q2 Table
B1 matches the September Q2 edition as the prior estimate. The
November benchmark took Q2 productivity from 1.4% to 2.1% and unit
labor costs from 1.2% to 1.9%. The audit keeps this update outside the
Q2 preliminary-to-revised pair. Using the later Q2 row would reverse
the direction of the regular Q2 unit labor cost revision.
[September revised PDF](https://www.dol.gov/newsroom/economicdata/prod2_09032026.pdf) · [November preliminary PDF](https://www.dol.gov/newsroom/economicdata/prod2_11052026.pdf)

```sh
uv run python scripts/audit_productivity_vintages.py \
  --archive data/quarantine/productivity-costs-20261205.79j9o6
```

The retained audit reproduced byte for byte with SHA-256
`8cf6828b7053b0521edcc9e97e83d53884892d9ae7b073da5c439bc96d667709`.

## Observe the scheduled Q3 revision

BLS scheduled the Q3 revised edition for December 8 at 8:30 a.m.
Eastern. Direct requests to the BLS website from the collection
runtime returned HTTP 403. The Department of Labor's public economic
data index linked the November preliminary edition, and the December
dated URL returned HTTP 404 in advance of release. The collector
will request the Department of Labor index and dated revised PDF at
8:31 and 8:36 a.m. Eastern (13:31 and 13:36 UTC). An eligible poll
must corroborate the exact dated link, verify the edition and table
values, and receive both responses within its scheduled receipt
window. The pair becomes visible at the poll's actual local
publication time. A difference between the revised report's prior
row and the staged preliminary values blocks the comparison.
[December BLS schedule](https://www.bls.gov/schedule/2026/12_sched_list.htm) · [Department of Labor economic data index](https://www.dol.gov/newsroom/economicdata)

The preliminary PDF, release USDL 26-1631, was verified and staged
at `2026-12-06T00:42:34.501824+00:00`. Both scheduled polls are loaded.
The revised edition and matched IWM and SPY market evidence remain
pending.

```sh
uv run python scripts/observe_productivity_release.py status
```

## Observe IWM and SPY through the regular opening

The December 8 market collector requests IWM and SPY in the same
IEX REST snapshot around the release and equity open. The jobs launch
at 8:29, 8:36 and 9:29 a.m. Eastern. Release samples target 8:29:50,
8:30:05, 8:31:05 and 8:36:05. Opening snapshots target 9:29:50 and
9:30:02, then 2 and 32 seconds after each of the first 30 minutes
ends. The last request targets 10:00:32. This uses 66 HTTPS requests
and leaves the scheduled XLF and SPY WebSocket capture available.
[Alpaca stock snapshots endpoint](https://docs.alpaca.markets/us/reference/stocksnapshots-1)

Each request has a five-second receipt window and a verified local
publication clock. The latest quote keeps its exchange and response
times, with stale or unusable quotes marked explicitly. An opening
minute counts only when the snapshot contains that exact completed
bar. If both requests observe it, the readout compares their OHLCV
values and records a change when they differ. A missing or late
sample stays visible, and no value fills a gap. The BLS edition is
listed only when its verified pair was already published locally by
the snapshot's publication time. Sampled quotes leave gaps between
requests.

The private runtime preflight returned HTTP 200 with both symbols and
their minute bars. Its off-hours quotes were stale for IWM and unusable
for SPY. All three launch times are loaded and the 66 scheduled
samples are still pending.

```sh
uv run python scripts/observe_productivity_market.py status
```

## Account for NFIB's same-morning survey

NFIB publishes its monthly Small Business Economic Trends index at
6:00 a.m. Eastern on the second Tuesday. That places the November
report on December 8, two and a half hours before the scheduled BLS
revision. NFIB's December 3 jobs release had already reported a net
15% planning to hire, 35% with unfilled openings and a net 25%
planning to raise compensation, all seasonally adjusted. The
full report's net share expecting higher real sales is a separate
survey item. It was absent from the earlier jobs edition.
[NFIB publication schedule](https://www.nfib-sbet.org/) · [December 3 jobs release](https://www.nfib.com/news/press-release/nfib-jobs-report-small-business-labor-market-cools-but-remains-solid-in-november-2/)

The October control corroborated hiring plans at 18% and openings at
36% across the early and full editions. The October full report
placed expected real sales at net 9%, unchanged from September.
The November jobs PDF was staged on December 6 at
`00:58:14.110079 UTC`. That local clock establishes its availability
for the December 8 checks. The release-day comparison will show any
changes in hiring plans or openings between the two November editions.
[October jobs PDF](https://www.nfib.com/wp-content/uploads/2026/11/NFIB-October-2026-Jobs-Report.pdf) · [October full PDF](https://www.nfib.com/wp-content/uploads/2026/11/SBET-Report-October-2026.pdf)

The collector polls NFIB at 6:01, 6:06, 8:26 and 9:26 a.m. Eastern.
Each poll reads the portal's public current-edition pointer and
verifies the cover month and seasonally adjusted rows in the linked
PDF. Pointing at a future survey in configuration metadata does not
establish publication. The IWM and SPY readout now shows which NFIB
and BLS receipts were available by each market snapshot's local
publication time. Their appearance on the same morning limits what
one opening observation can say about the BLS revision's role.

```sh
uv run python scripts/observe_nfib_context.py status
```

## Compare the opening samples with later IEX bars

Two December 8 pulls request the same IWM and SPY opening minutes
from the raw IEX historical endpoint at 10:20 a.m. and 4:05 p.m.
Eastern. Each request covers the minute starts from 9:30 through
9:59 and preserves the original pages, request parameters, HTTP
body receipt and local publication clocks. The December 4 control
verified all 30 requested minutes for each symbol.
[Alpaca historical bars endpoint](https://docs.alpaca.markets/us/reference/stockbars)

The comparison checks open, high, low, close and volume against
both opening snapshots for the same symbol and minute. It records
the original publication clock when an opening bar was observed
and distinguishes a bar found only in later history. Each later
pull also retains its own availability clock. Changes between the
two historical pulls are reported separately from changes between
an opening snapshot and history.

The 4:15 p.m. release research audit includes this comparison.
Both historical pulls and the opening snapshots remain pending.

```sh
uv run python scripts/audit_productivity_opening_history.py status
```
