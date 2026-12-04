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
