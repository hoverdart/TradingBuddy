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

```sh
uv run python scripts/audit_eia_crude_inventory.py --archive /path/to/private/eia-archive --fetch
uv run python scripts/audit_eia_crude_inventory.py --archive /path/to/private/eia-archive
```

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

## December and January receipt pilot

The observer polls the six Wednesday releases from December 9, 2026
through January 13, 2027. The Mac starts attempts at 10:31 and
10:36 a.m. Eastern. These are observation times. The collector allows
starts within ten minutes of the planned 10:30 release to account for
launch delays. The source calendar checked at deployment showed the
standard time for all six planned dates. A changed release date or a
stale payload leaves the affected attempt unverified.
[Official release schedule](https://www.eia.gov/petroleum/supply/weekly/schedule.php)

The modernized national JSON table supplies the published weekly
change in thousands of barrels. The companion `psw00.csv` must
identify the scheduled release date and agree with the JSON on both
weeks' U.S. stock levels. One HTTP attempt contains both source
responses and their UTC clocks. The checksum-bound publication marker
determines when the completed attempt becomes visible. The collector
retains failed requests and stale editions. A later verified change
stays in the timeline alongside the first verified result. An
interrupted archive can receive a new publication marker at recovery.
[EIA description of the new files](https://irtest.eia.gov/wpsr/description.pdf)

The December 2 control is collected separately from scheduled data.
It verifies the endpoints and schema on an edition whose release date
has already passed. Status at a cutoff shows only attempts published
by that time.

```sh
uv run python scripts/observe_eia_crude_inventory.py preflight
uv run python scripts/observe_eia_crude_inventory.py status --release-date 2026-12-09
uv run python scripts/observe_eia_crude_inventory.py status --release-date 2026-12-09 \
  --as-of 2026-12-09T15:35:00Z
```

The observer stores receipts under
`data/quarantine/eia-crude-release-observer-v1/` in the private forward
archive. Pass `--root` to inspect an archive copy. The observer remains
a research data collector. Candidate decision times and market-data
evaluation remain open.

The December 2 control returned 422,194 thousand barrels, 418,906
the prior week and a published increase of 3,287. Both HTTP responses
matched the expected release. The read-only check withheld the live
preflight attempt one microsecond before its local publication marker
and included it at the marker. Fixtures covered a stale release, a
later revision and a reopened archive after an interrupted write.

The deployed LaunchAgent loaded all twelve calendar triggers. A
manual launch outside the pilot window exited cleanly. The first
scheduled observation is December 9, and there were zero scheduled
attempts at verification. The private deployment receipt has SHA-256
`2a76d115832464c245c20281590451f7188f4e5a7c8f570069442c4c2b32e26b`.
