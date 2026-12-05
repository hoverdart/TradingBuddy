# C20. An EIA crude inventory draw and XLE continuation

Would a reported decline in U.S. commercial crude stocks add useful
context to a fixed long-only XLE continuation setup after the weekly
release? The comparison would use the same setup on the same eligible
release days in two arms. The conditioned arm would attempt the setup
only after a reported draw. The comparator would attempt the same
setup regardless of the direction of the inventory change. Both arms
would require the same source receipt and quote coverage. Cash days,
rejected entries and missed fills would stay in the comparison.
[Candidate log](../claims.yaml)

A draw is a negative weekly change in national commercial crude stocks
excluding the Strategic Petroleum Reserve. The hypothesis concerns a
reported change. Testing a surprise would require an independent,
timestamped expectation. Other figures arrive in the same release and
may also move energy equities. XLE holds energy companies and adds
company and broad-market exposure to any oil-price response. SPY would
remain a separate context series.
[EIA Table 4 example](https://www.eia.gov/petroleum/supply/weekly/archive/2026/2026_02_04/pdf/table4.pdf) · [State Street fund description](https://www.ssga.com/us/en/individual/etfs/state-street-energy-select-sector-spdr-etf-xle)

## Calendar and source contract

The source audit takes every scheduled release in 2026 through May 29,
the existing validation endpoint. It rebuilds the calendar from the
EIA's Wednesday 10:30 a.m. Eastern schedule and its published
exceptions. It checks the release date and reference week in each
edition and the current and prior week columns in the linked Table 4
CSV. The audit uses the table's `Difference` field from the row
`Commercial (Excluding SPR)`. The PDF tables show fewer decimals.
EIA calculates changes from unrounded values.
[EIA archive](https://www.eia.gov/petroleum/supply/weekly/archive/) · [Release schedule](https://www.eia.gov/petroleum/supply/weekly/schedule.php) · [Table 4 methodology note](https://www.eia.gov/petroleum/supply/weekly/archive/2026/2026_02_04/pdf/table4.pdf)

The HTTP receipt binds the request and response clocks, exact body and
checksum. The later of the edition-page and table receipts governs
local availability in this audit. The schedule supplies an expected
time. HTTP `Last-Modified` describes server file metadata. Actual
publication and local receipt at the original release remain unknown.
The archived copies can establish what their tables say today.

## Pilot results

All 21 expected editions had a matching archive page and Table 4 CSV.
Four fell in exploration and 17 in validation by release date. The
scheduled times fell inside regular NYSE sessions. Eighteen were at
10:30 a.m. Eastern. January 22, February 19 and May 28 were Thursday
noon releases. The recorded changes included ten draws and eleven
builds. These counts describe the inventory series.

The three extracted figures in each CSV agreed with the corresponding
PDF at the PDF's displayed precision. Even at the CSV's three-decimal
precision, six editions had a difference of 0.001 million barrels
between the stated change and a subtraction of the displayed levels.
On January 7 the published change was −3.831 million barrels, while
the displayed levels imply −3.832 million barrels. All 21 CSV
`Last-Modified` headers preceded their scheduled release. All 21
local receipts came after the original release dates. None provides
an intraday observation clock for those dates.
[January 7 edition](https://www.eia.gov/petroleum/supply/weekly/archive/2026/2026_01_07/wpsr_2026_01_07.php) · [May 28 edition](https://www.eia.gov/petroleum/supply/weekly/archive/2026/2026_05_28/wpsr_2026_05_28.php)

The private `eia-crude-inventory-v1-20261205.q4ABr884` archive contains
44 response receipts, the PDF display check and the coverage result.
Reading the saved inputs offline reproduced the coverage JSON byte for
byte. Its SHA-256 is
`b02ed30aa93d4a9300fe1b103bc539919a272fab3437aa55ce8890e07fb7ee8b`.

## Prospective requirements

Before a market-data evaluation, require a matching newly released
edition and a timestamped local receipt available before the entry
cutoff. The EIA is transitioning the release files in December 2026
and January 2027. Verify the current release channel and field mapping
before prospective collection. Freeze the trigger window, entry
cutoff, fill and exit assumptions, quote coverage, sizing and
minimum number of independent weekly releases during registration.
The source audit consumes no market prices or quotes.
[Publication formats and transition](https://www.eia.gov/petroleum/supply/weekly/) · [EIA information release service](https://ir.eia.gov/)

```sh
uv run python scripts/audit_eia_crude_inventory.py --archive /path/to/private/eia-archive --fetch
uv run python scripts/audit_eia_crude_inventory.py --archive /path/to/private/eia-archive
```
