# Separate quote clocks for the FOMC statement and conference

C9 asks whether quote liquidity needs to be checked again when the
FOMC press conference begins, even if quotes recovered after the
statement. Federal Reserve researchers study the conference as an
event after the statement and, on projection dates, the release of
the Summary of Economic Projections. A Treasury-market study also
examines the two activity windows separately. The first
TradingBuddy measurement would describe quote availability, age,
spreads and update gaps for each window. The liquidity limit and
any decision rule remain open. [Federal Reserve conference study](https://www.federalreserve.gov/econres/notes/feds-notes/questions-and-answers-the-information-content-of-the-post-fomc-meeting-press-conference-20211012.html) · [Federal Reserve Treasury market study](https://www.federalreserve.gov/econres/notes/feds-notes/how-do-principal-trading-firms-and-dealers-trade-around-fomc-statement-releases-20201231.html)

## December 9 schedule receipts

The annual calendar lists a two-day December 8–9 meeting and marks
it as a projection meeting. The monthly calendar gives two slots on
December 9 within the full equity session. The meeting slot supplies
the scheduled reference for observing the statement. The statement's
first receipt and the actual start of the press conference still need
their own observations. [Fed annual calendar](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) · [Fed December calendar](https://www.federalreserve.gov/newsevents/2026-december.htm)

| December 9 checkpoint | Eastern | UTC |
| --- | --- | --- |
| Regular equity session opens | 9:30 a.m. | 14:30 |
| Fed meeting slot | 2:00 p.m. | 19:00 |
| Fed press-conference slot | 2:30 p.m. | 19:30 |
| Regular equity session closes | 4:00 p.m. | 21:00 |

All three public responses arrived around 18:31 UTC on December 4
and replayed from the private archive. The broadcast page still
displayed the October 28 conference, even though the December
calendar linked it for the December 9 event. This gives a concrete
case where an official link exists before its destination identifies
the target session. A later page update can establish when the
target page was seen. The conference start needs separate proof.
[Federal Reserve broadcast page](https://www.federalreserve.gov/live-broadcast.htm) · [Calendar receipt audit](../../scripts/audit_fomc_quote_calendar.py)

For an eventual comparison, hold the instrument, quote feed and
decision clock fixed across the eligibility rules. A one-venue
quote study needs to keep venue conditions distinct from the
consolidated market. Same-clock comparison dates, attribution when
announcements overlap, and any freshness or spread cutoff remain
open. No trading decision has been made for the December 9 meeting.

## December 9 IEX quote capture

The two read-only captures use the SPY and XLF pair on IEX and one
minute on either side of each scheduled slot. The connection opens
a minute before observation begins. Each capture stays connected
for ten extra seconds to record quotes delivered after the second
minute. The two windows are far enough apart to use one connection
at a time. [Alpaca WebSocket documentation](https://docs.alpaca.markets/us/docs/streaming-market-data) · [FOMC quote observer](../../scripts/observe_fomc_quote_window.py)

| December 9 event | Launch Eastern | First observation minute | Second observation minute |
| --- | --- | --- | --- |
| Statement schedule reference | 1:58 p.m. | 1:59–2:00 p.m. | 2:00–2:01 p.m. |
| Press conference schedule reference | 2:28 p.m. | 2:29–2:30 p.m. | 2:30–2:31 p.m. |

Each launch refreshes the public calendar and binds the archive
receipt used for the slot before opening a connection. An observed
slot change stops the connection. If the refresh is incomplete,
the report retains its receipt and identifies the earlier verified
calendar that supplied the schedule. A synthetic replay checked
those receipt boundaries and the revised-slot case.

The report counts quote events and the events actually available by
each minute's cutoff. It also measures quoted spreads, local update
gaps and the age of two-sided quotes when received. These windows
describe the scheduled clocks. Establishing the actual statement
receipt or conference start requires separate observations. Both
market-data runs are pending. [Capture tests](../../tests/test_fomc_quote_calendar.py)

## Public statement and broadcast receipts

The public-page jobs poll every ten seconds from one minute before
each December 9 slot through two minutes afterward. For the
statement, the observer uses the date-derived Fed URL and requires
the official statement headline and target date in the body. The
October 28 and September 16 statements follow that URL pattern. A
404 describes the response at that URL. The audit reports the last
observed non-target response and the first receipt of a validated
target page. [October 28 Fed statement](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm) · [September 16 Fed statement](https://www.federalreserve.gov/newsevents/pressreleases/monetary20260916a.htm)

The December 4 readiness check verified the archived October 28
statement and its printed 18:00 UTC release time. That archived
page was received on December 4. The December 9 statement candidate
returned HTTP 404 and the broadcast page still identified October
28. The scheduled polling jobs retain these publication checks
alongside the quote observations. A target-date broadcast page
would establish the page's local availability. The start of the
conference still requires separate evidence. [Fed broadcast page](https://www.federalreserve.gov/live-broadcast.htm) · [Publication observer](../../scripts/observe_fomc_publication.py)

### Implementation note and economic projections

The December 9 statement window also tracks the dated implementation
note and the accessible Summary of Economic Projections tables. The
annual Fed calendar marks this as a projections meeting. The September
meeting page lists the statement, the note and projections at the same
published clock. Each December document has its own original HTTP
receipt and body validation. The release clock printed on the page,
when present, remains separate from its first local receipt.
[Fed annual calendar](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) · [September meeting materials](https://www.federalreserve.gov/monetarypolicy/fomcpresconf20260916.htm)

The Mac preflight verified the June and September projections tables
and the October implementation note. Both December 9 candidate URLs
returned 404 on December 5. Two independent jobs are loaded for
1:58 p.m. Eastern on December 9, with ten-second polls from 1:59 to
2:02 p.m. Each first valid receipt bounds when that document was seen
locally. The 2:35 p.m. readout records the two components alongside
the statement. The quote study still treats the 2:00 p.m. observations
as a joint scheduled-policy window.
[June projections tables](https://www.federalreserve.gov/monetarypolicy/fomcprojtabl20260617.htm) · [October implementation note](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a1.htm)

The private preflight `fomc-companion-publications-preflight-v1/20261205T173640958103Z/summary.json`
records the original responses, the loaded jobs, and the native runtime
rehearsal of 19 poll slots per document. Its SHA-256 is
`d3d48cf87c5d260340b4dfc0a2d0f7138c3d4ab02b660ba2911b3e70068bb5d7`.

## Historical quote context for the two clocks

The sample uses the three most recent scheduled FOMC meetings
outside the frozen v0 holdout. Each meeting is paired with the
Wednesday seven calendar days earlier at the same Eastern times.
July and September were outside the sample because they overlap
the holdout. April's named calendar URL returned a 404, and the
Fed's numeric April calendar supplied both scheduled slots. The
requests for both URLs are retained. [Fed annual calendar](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) · [March calendar](https://www.federalreserve.gov/newsevents/2026-march.htm) · [April calendar](https://www.federalreserve.gov/newsevents/2026-04.htm) · [October calendar](https://www.federalreserve.gov/newsevents/2026-october.htm)

The audit verified **114,512 IEX SPY and XLF quote records** in 28
pages for 24 symbol-and-time windows. Each window covers one
minute on either side of its slot. The records have exchange event
times and later page receipts. Original quote receipt times remain
unknown. Each two-sided record contributes to the median spread.
The gap calculation counts identical books at the same timestamp
once and excludes conflicting books.
[Historical quote audit](../../scripts/audit_fomc_historical_quotes.py)

| FOMC slot (Eastern) | Comparison date | SPY median spread before → after, FOMC day (bp) | SPY median spread before → after, earlier Wednesday (bp) |
| --- | --- | ---: | ---: |
| March 18, 2:00 p.m. | March 11 | 0.450 → 1.500 | 0.593 → 2.074 |
| March 18, 2:30 p.m. | March 11 | 0.600 → 0.901 | 0.444 → 0.444 |
| April 29, 2:00 p.m. | April 22 | 1.548 → 3.521 | 0.282 → 0.423 |
| April 29, 2:30 p.m. | April 22 | 2.538 → 2.116 | 0.423 → 0.423 |
| October 28, 2:00 p.m. | October 21 | 0.648 → 1.946 | 0.388 → 0.388 |
| October 28, 2:30 p.m. | October 21 | 0.519 → 0.648 | 0.387 → 0.387 |

SPY's median spread widened after all three statement slots. The
March 11 comparison also widened, by more than the March 18
statement window. Around the conference slots, SPY widened twice
and narrowed once. XLF's March 18 conference median spread stayed
near 2.03 bp while its longest gap between unambiguous two-sided
updates grew from 1.64 to 3.29 seconds. These observations describe
one venue. The previous Wednesdays match weekday and time. Other
announcements and market conditions on those dates remain
uncontrolled. March was the only meeting in the sample with scheduled
economic projections. [Fed annual calendar](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm)

## The same windows in consolidated SIP data

The SIP audit used the same six days, two clocks, two symbols and
minute boundaries as the IEX audit. It verified 200,952 quote
records across 34 pages in 24 windows. SIP and IEX archives and
statistics are kept separate. Both histories use provider quote
timestamps. Original subscriber receipt times remain unknown.
[Alpaca market-data feeds](https://docs.alpaca.markets/us/docs/about-market-data-api) · [Historical quotes audit](../../scripts/audit_fomc_historical_quotes.py)

| FOMC slot (Eastern) | SPY IEX median spread before → after (bp) | SPY SIP median spread before → after (bp) |
| --- | ---: | ---: |
| March 18, 2:00 p.m. | 0.450 → 1.500 | 0.150 → 0.300 |
| March 18, 2:30 p.m. | 0.600 → 0.901 | 0.300 → 0.300 |
| April 29, 2:00 p.m. | 1.548 → 3.521 | 0.422 → 0.704 |
| April 29, 2:30 p.m. | 2.538 → 2.116 | 0.282 → 0.282 |
| October 28, 2:00 p.m. | 0.648 → 1.946 | 0.389 → 0.649 |
| October 28, 2:30 p.m. | 0.519 → 0.648 | 0.389 → 0.389 |

SPY's median spread widened after all three statement slots in both
feeds. The SIP conference medians were the same before and after
to three decimals on all three days. In the March 18 XLF conference
window, the IEX longest gap grew from 1.64 to 3.29 seconds while
the SIP longest gap shrank from 2.04 to 1.02 seconds. The March 11
comparison's SPY median widened in IEX and stayed at 0.296 bp to
three decimals in SIP. These six days leave the liquidity limit and
the relationship between venue and consolidated conditions open.

## Equal weighting by observed second

An update-by-update median gives more weight to times when more
records arrive. Market-quality studies also use spread measures
weighted by time. Here each second supplies at most one sample,
using its latest unambiguous two-sided book. A second with no
update or with an unusable or conflicting latest book stays blank.
The audit also computes a median using one eligible book per
distinct event timestamp to show the effect of weighting without
counting duplicate copies or ambiguous timestamps. [SEC DERA spread definitions](https://www.sec.gov/files/dera_wp_tick-size-threshold-analysis.pdf#page=20) · [Sampling audit](../../scripts/audit_fomc_historical_quotes.py)

| Feed | Eligible seconds out of 2,880 | No update | Unusable or conflicting latest book |
| --- | ---: | ---: | ---: |
| IEX | 2,598 | 220 | 62 |
| SIP | 2,698 | 149 | 33 |

| SPY window | Median per record, before → after (bp) | Median per eligible timestamp (bp) | Median per eligible second (bp) |
| --- | ---: | ---: | ---: |
| October 28 statement, IEX | 0.648 → 1.946 | 0.648 → 2.075 | 0.778 → 6.481 |
| April 29 conference, SIP | 0.282 → 0.282 | 0.282 → 0.282 | 0.141 → 0.282 |

All three SPY statement windows still showed wider median spreads
after the scheduled release in both feeds under equal-second
sampling. The October IEX post-statement minute supplied 59 of
60 eligible seconds. In April, the SIP conference-period difference
appeared only after weighting eligible seconds equally. The audit
uses historical quote event times. Receipt-time coverage for the
December 9 windows remains pending.

## December 16 prospective comparison

The comparison rule uses the Wednesday one calendar week after
the December 9 meeting. December 16 is a full equity session. The
observer binds the December 9 calendar and maps its two Eastern
clocks to the comparison date. Both jobs use SPY and XLF on IEX
and the same one-minute windows, receipt rules and report fields
as the meeting-day capture. [NYSE trading hours](https://www.nyse.com/trade/hours-calendars) · [FOMC quote observer](../../scripts/observe_fomc_quote_window.py)

| December 16 checkpoint | Launch Eastern | Observation window Eastern |
| --- | --- | --- |
| Matched statement clock | 1:58 p.m. | 1:59–2:01 p.m. |
| Matched conference clock | 2:28 p.m. | 2:29–2:31 p.m. |

The comparison date has scheduled morning releases. Census lists
retail sales at 8:30 and inventories and sales at 10:00 a.m.
The Fed lists industrial production at 9:15 a.m., and BLS lists
employer compensation costs at 10:00 a.m. The date is a weekday
and clock match. The study leaves other news and market conditions
uncontrolled. [Census release schedule](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [Fed December calendar](https://www.federalreserve.gov/newsevents/2026-december.htm) · [BLS December schedule](https://www.bls.gov/schedule/2026/12_sched_list.htm)

## Live spread samples at each second's cutoff

The December 9 and December 16 reports apply the same per-second
sampling rule to verified live IEX frames. Each provider event is
assigned to its own second. The verifier takes the latest event
received by that second's end and samples its spread when the book
is unambiguous and two-sided. A receipt at the boundary qualifies.
A later copy is counted as late and cannot change that sample. The report
also counts seconds with only late updates. [Sampling code](../../scripts/quote_second_spreads.py) · [Receipt tests](../../tests/test_fomc_quote_calendar.py)

Replaying the retained December 4 employment-release IEX capture
verified this report with provider data. SPY had 50 eligible
samples in the 60 seconds after the scheduled release. Forty-four
SPY records arrived after their own second ended. XLF had no
eligible second samples in that minute, even though two individual
timestamps supplied unambiguous two-sided books. The final update
within each second governs eligibility for this measure.
[December 4 employment quote capture](2026-12-04-employment-quote-window.md)

## Live comparison readout

One readout replays the four original IEX captures and the
December 9 public-page receipts as of a specified UTC time. It
waits for the quote window and its ten-second receipt grace
period, then checks the archived calendar binding and raw frame
digest. The report distinguishes a pending window, a missing
completed receipt, an interrupted capture and an archive that
fails verification.

For each checkpoint, both verified quote windows must match the
same Eastern clock before the report compares their spreads.
Each minute includes its count of eligible seconds, median spread
across those seconds, longest gap between quote receipts including
the window edges, and median age of usable books when received.
For each symbol, the readout subtracts the before median from the
after median on each date, then subtracts the comparison-day change
from the meeting-day change. If either minute has zero eligible
seconds, its date's change is unavailable. These are descriptive
differences across two sessions.

The public-page rows preserve the first locally received response
showing the target date and, when available, the preceding valid
response without that date. The statement page can also supply
its printed release time. Actual conference start remains
unmeasured. The local readout is scheduled for 2:35 p.m. Eastern
on both December 9 and December 16. As of December 4, all four
quote windows and both scheduled public-page observation
windows were pending.
[Live study readout](../../scripts/audit_fomc_live_study.py)
