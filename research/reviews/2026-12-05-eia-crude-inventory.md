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

## Quote coverage around the scheduled release

The quote audit requests XLE and SPY for the minute before and the
minute after each of the 21 scheduled marks. Each comparison uses the
preceding full NYSE session without an EIA release at the same Eastern
clock. Three holiday releases retain their noon comparison. This
matches the clock and nearby market conditions, with a different
weekday and possible other news. SIP and IEX use separate requests,
raw archives and reports.

For each minute the audit takes the latest event in each second and
uses its spread when the event has one unambiguous two-sided book.
Seconds without an eligible event contribute no spread. The paired
spread comparison uses only pairs with all four
minute medians. The reports retain every window, including empty or
unavailable ones. These are event-time measurements from later
historical responses. Original market receipt remains unknown.
[Alpaca historical quote endpoint](https://docs.alpaca.markets/us/reference/stockquotes-1)

All 168 symbol and feed windows verified. Each row below has 21
complete pairs. The last column takes the median of the paired
differences between the release-session spread change and the
comparison-session spread change.

| Feed | Symbol | Median sampled seconds in the release minute before / after | Median paired spread change difference (bp) |
| --- | --- | ---: | ---: |
| SIP | XLE | 56 / 58 | +0.000843 |
| IEX | XLE | 56 / 58 | +0.000485 |
| SIP | SPY | 59 / 59 | +0.000043 |
| IEX | SPY | 59 / 59 | +0.281590 |

The median XLE change relative to its matched sessions was close to
zero on both feeds. SPY's median IEX change was larger, while its
median SIP change was close to zero. This is a description of these
quote windows and leaves execution costs and market impact unresolved.

```sh
uv run python scripts/audit_eia_release_quotes.py \
  --eia-archive /path/to/private/eia-archive --feed sip
uv run python scripts/audit_eia_release_quotes.py \
  --eia-archive /path/to/private/eia-archive --feed iex
```

The private result directory is
`eia-release-quotes-20261205.gWYYfAhU`. The SIP and IEX result hashes are
`cde879ef3a1aeadc6edd4cf2d83bb71eb0c35bae5520c2ded1275b5c6ada326d`
and `e090cc6681d65ab1716d01631fe8cbbb6a87c1dcd871a268435c65c1269f2ed7`.

## Prospective IEX quote receipts

The account accepted the live IEX subscription for XLE and SPY. Live
SIP returned error 409, which Alpaca documents as insufficient
subscription. The historical SIP archive remains a separate source.
[Alpaca feed definitions](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#url) · [Stream error codes](https://docs.alpaca.markets/us/docs/streaming-market-data#errors)

The Mac schedules one IEX capture per release and one per preceding
full non-release session, from December 8 through January 13. The
capture starts before the 10:29–10:38 a.m. Eastern window. It preserves
original frame bytes and local receipt times. The verifier reconstructs
the quote state at 10:30, 10:31, 10:36 and 10:38. On release sessions
it also checks the exact clock of the first verified EIA receipt within
the window. Each check uses events strictly before the cutoff whose
frames arrived at or before it. The check covers events in the prior
minute. Two conflicting books at the newest event time leave the quote
unresolved.

The synthetic CLI check joined an EIA receipt to the quote that arrived
at its exact publication time. A quote received one microsecond later
stayed out. All twelve LaunchAgent triggers were loaded. The live
transport preflight acknowledged both symbols and the off-window
manual launch exited cleanly. The scheduled quote archive was empty at
deployment. Private deployment receipt SHA-256
`3a30e1a8a8729aeaafcb017c50b395af951eab43ae4f42e60b354fc0a921d444`.

```sh
uv run python scripts/observe_eia_release_quotes.py plan
uv run python scripts/observe_eia_release_quotes.py verify --session 2026-12-09
```

### Completed-minute bars on the same IEX connection

The observer subscribes to initial and updated one-minute bars for
XLE and SPY alongside their quotes. The nine-minute observation
window and its four checkpoints keep the same clocks. The connection
continues for 45 seconds after the window so it can record updates
to the final minute. Those late frames contribute to the
after-capture view. Earlier cutoffs keep their original evidence.
[Alpaca minute and updated bars](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#bars)

The bar grid lists completed minutes in the window. Each available
row includes the selected bar version, UTC availability and original
frame hash. It withholds prematurely received bars, duplicate
originals and revisions without a usable original. The quote and bar
views use the same cutoff when aligning to the first verified EIA
receipt. Their archived state is reconstructed from local frame
timestamps after capture.

A synthetic mixed frame supplied a quote and a bar together. The bar
arrived one microsecond after the minute close and was absent at the
close. The EIA-aligned report selected the version visible at the
publisher receipt. An update to the final minute appeared only in the
after-capture grid. The previous quote-only fixture reproduced byte
for byte with the reader.

The revised LaunchAgent loaded the same twelve calendar triggers. A
live transport preflight acknowledged all three channels for both
symbols, and the off-window launch exited normally. There were zero
scheduled archives at verification. The private deployment receipt
has SHA-256
`63764eaf59af79f218220205b00efc0ed186e126c821fde6411013a6b6615c7b`.
The synthetic mixed capture report has SHA-256
`025291da4c3c84e76fb8fed161f3f235ae5081f94c882000a55327bec0f0cbcf`.

### Pair release and comparison receipts at the same offset

The paired audit uses the first verified EIA receipt published inside
the release window. It measures the offset from the scheduled mark
and applies the exact same offset to the preceding comparison
session. Each side reports visible quotes and completed bar versions
for XLE and SPY at its own cutoff, with any missing or ambiguous input
listed by symbol and minute. Market receipts are reconstructed after
capture ends. The publisher time comes from its archive publication
marker.

A complete pair has usable two-sided quotes and all expected closed
minutes from the capture start on both sides. The comparison offset is
assigned after the release for this input coverage check. A prospective
comparison decision time and the continuation rule remain open.
The audit counts pending captures, missing windows, invalid archives,
and publisher receipts that arrived after the observation window.
Each pair keeps both market manifest and frame hashes when verified.

```sh
uv run python scripts/audit_eia_matched_receipts.py
uv run python scripts/audit_eia_matched_receipts.py --release-date 2026-12-09
```

The pre-window archive check found six pending pairs. The synthetic
archive check matched a 64-second publisher offset on both sessions,
rejected a comparison archive with changed frame bytes, and withheld
a publisher receipt one microsecond after the window. The private
`eia-matched-receipts-20261205.w9Wh5crk/complete-pair.json` report has
SHA-256
`e64c34141048362ac41d3ad26bf8418fc9d61ba6ce32a10e9f8acc1e991cef8b`.

### Draft timing for a same-release continuation comparison

The proposal starts its reference at the first whole minute at or
after the first verified EIA receipt in the existing eight-minute
publisher window. The draft takes the high of three completed XLE
IEX bars and asks whether the next completed minute closes above it.
It places the decision clock one minute after that confirmation bar
ends so the observation plan can include delayed bars. Both proposed
arms share the release session, decision clock and market inputs. The
inventory draw would be the only difference between them. These are
draft parameters. Execution rules and prospective evaluation remain
unresolved.
[C20 timing proposal](../proposals/c20-eia-continuation-clock-v1.json)

| Hypothetical receipt | Draft decision (Eastern) | Observe through (Eastern) |
| --- | --- | --- |
| Just after the 10:31 poll | 10:37 | 10:38 |
| Just after the 10:36 poll | 10:42 | 10:43 |
| At the 10:38 eligibility boundary | 10:43 | 10:44 |

The Mac now records supplemental IEX frames through 10:44 a.m.
Eastern and keeps the existing 45-second update grace after the
capture. The publisher receipt window and primary paired audit still
end at 10:38. The synthetic replay retained the new 10:43 bar with
the primary quote, bar and publisher projections unchanged. The
previous combined archive reproduced byte for byte.

The twelve LaunchAgent triggers verified at their original times.
The live transport preflight acknowledged quotes, bars and updates
with the extended window. There were six pending release pairs and
zero scheduled market captures at verification. The draft clock
check uses neither sampled market outcomes nor an execution path.

```sh
uv run python scripts/plan_eia_continuation_clock.py
```

The private `eia-continuation-clock-20261205.bJH0mc53/clock-plan.json`
report has SHA-256
`d88b44b45d53cedb3a28f05fd8b5a895f7421faf3ceeded479e5dfde4d009b1b`.
The deployment receipt has SHA-256
`a9080c4f450798c75d7009401adb3ddd97d4953ad4848847de5eed651a26e454`.

### Rehearse the draft setup from synthetic receipts

The rehearsal generates EIA publisher receipts and XLE IEX frames in a
temporary archive. It uses the existing publisher and market verifiers,
then records the four XLE minute states visible at the draft cutoff. Each
usable minute retains its selected frame hash, receipt time and bar version.
Both arms share the same cutoff, bars and quote check. This rehearsal
requires a two-sided XLE quote at the cutoff. Quote freshness and spread
thresholds, sizing, costs and exits remain unresolved.

| Synthetic case | Ungated | Draw-gated |
| --- | --- | --- |
| Inventory draw with a close above the reference high | Present | Present |
| Inventory build with identical market frames | Present | Filtered by inventory |
| Confirmation close equals the reference high | Absent | Absent |
| Missing reference minute, late confirmation or late quote | Withheld | Withheld |
| Revision lifts the close above the high at the cutoff | Present | Present |
| Same revision arrives one microsecond after the cutoff | Absent | Absent |
| Receipt just after the second poll, with the later market frames | Present | Present |
| First publisher receipt arrives one microsecond after its window | Withheld | Withheld |

```sh
uv run python scripts/rehearse_eia_continuation.py
```

Two runs produced identical reports for all ten synthetic cases. The
private `eia-continuation-rehearsal-20261205.enj9Pn/rehearsal.json` report
has SHA-256
`dfb2f718910657b3e5999aea33a88423c9da51ffbad459c5871dd1bc2617a39b`.
