# Overnight quote coverage before the December 6 rollout

Alpaca's rollout notice places consolidated overnight exchange data
from 9:00 p.m. to 4:00 a.m. Eastern beginning December 6. The 8:00 to
9:00 p.m. exchange pause is a separate hour when ATSs can still operate.
FINRA describes the reported trade date as starting at 8:00 p.m.
Eastern, so a Sunday overnight event can belong to Monday's trade date.
Alpaca lists consolidated SIP and overnight ATS as separate feeds.
[Alpaca rollout](https://docs.alpaca.markets/us/docs/nms-exchanges-235-overnight-dec-6-2026-faq) · [FINRA extended-hours guidance](https://syndication.finra.org/content/extended-hours-trading-know-facts-0)

TradingBuddy stores event timestamps in UTC and derives each row's
`session_date` from the event's New York civil date. It checks regular
session membership against the published exchange open and close. The
fixture kept a Sunday 9:00 p.m. event on Sunday's civil date, even
though UTC was already Monday. Only the 9:30 a.m. Monday event counted
toward regular-session coverage. Historical quotes still lack their
original receipt times.
[Snapshot normalization](../../src/tradingbuddy/data/snapshots.py) · [Boundary tests](../../tests/test_overnight_quote_rollout.py)

## NYSE Arca trade date and settlement calendar

NYSE Arca assigns the following calendar date to executions
during its 9:00 p.m.–midnight Eastern overnight interval. After
midnight, executions carry that day's date until the 4:00 a.m.
transition. The overnight projection checks that the candidate
date has a regular session. That keeps the closed evening
before a holiday distinct from the holiday evening when an
eligible next session exists.
[NYSE Arca trade dates and holiday hours](https://www.nyse.com/publicdocs/nyse/markets/nyse-arca/rule-interpretations/2026/Extended_Hours_Trading_%28Arca_Equities%29_%2811.10.2026%29.pdf#page=4) · [NYSE holiday calendar](https://www.nyse.com/trade/hours-calendars)

| Projected execution time Eastern | New York event date | NYSE Arca trade date | Alpaca calendar settlement date |
| --- | --- | --- | --- |
| December 6, 8:59:59.999999 p.m. | December 6 | — | — |
| December 6, 9:00 p.m. | December 6 | December 7 | December 8 |
| December 7, midnight | December 7 | December 7 | December 8 |
| December 7, 9:00 p.m. | December 7 | December 8 | December 9 |
| December 24, 3:59:59 a.m. | December 24 | December 24 | December 28 |
| December 24, 9:00 p.m. | December 24 | — | — |
| January 17, 9:00 p.m. | January 17 | — | — |
| January 18, 9:00 p.m. | January 18 | January 19 | January 20 |

Alpaca's trade-date and settlement-date requests returned the
same 29 rows. All 29 core session schedules agree with the
installed NYSE calendar. The archived broker row for December 7
reports `session_open` as `0400`, so the overnight projection
uses the exchange's rule for its 9:00 p.m. boundary. The table
describes the dates a hypothetical execution would carry. The
quote archives retain their actual UTC timestamps and local
event dates.
[Alpaca paper calendar](https://docs.alpaca.markets/us/v1.4.2/reference/getcalendar-1) · [Calendar audit](../../scripts/audit_overnight_trade_dates.py)

The private report under `data/quarantine/overnight-trade-date-calendar-v1/`
has SHA-256 `f123fa43565bed140eb00632624f6e4642637e19c0f7f4ec24415dcb788eaa93`.

```sh
uv run --no-sync python scripts/audit_overnight_trade_dates.py --as-of 2026-12-04T20:51:53.306671Z
```

## Reference captured before launch

The prelaunch reference is Sunday, November 29, and the launch check
uses Sunday, December 6. Each historical request covers the minute
before and the minute after 9:00 p.m. Eastern. A separate SIP request
uses the first regular open the following morning, with the same
one-minute boundaries. SIP and Blue Ocean ATS each have their own
overnight request and archived responses.
[Alpaca historical quote endpoint](https://docs.alpaca.markets/us/reference/stockquotes-1)

| Reference window and feed | SPY updates before | SPY updates after | XLF updates before | XLF updates after |
| --- | ---: | ---: | ---: | ---: |
| Sunday 9:00 p.m. Eastern, SIP | 0 | 0 | 0 | 0 |
| Sunday 9:00 p.m. Eastern, Blue Ocean ATS | 3,036 | 3,665 | 2 | 0 |
| Monday 9:30 a.m. Eastern, SIP | 5,150 | 34,977 | 271 | 5,870 |

Each overnight request returned one page and completed successfully.
The Monday SIP window returned five pages. Only the updates after the
specified Monday opening boundary were counted in regular-session
coverage. These counts summarize quote messages in the sampled windows.

The reference report reproduced from the original archived pages. Its
SHA-256 is
`bcf01305fb43583fd8975c41c6391b854a56061be40efbc53d968dae9c2415e0`.
The launch check is scheduled for December 7 at 9:48 a.m. Eastern, two
minutes after the latest window clears the historical feed delay. Live
overnight receipt timing and launch-window coverage remain unverified.

```sh
uv run --no-sync python scripts/audit_overnight_quote_rollout.py reference
```

[Quote coverage audit](../../scripts/audit_overnight_quote_rollout.py)

### Exchange codes on the bid and ask

The exchange's operational notice confirms a 9:00 p.m. Eastern
Sunday start for NYSE Arca and a 4:00 a.m. transition to its
early session. The launch readout counts the bid and ask
exchange codes on two-sided quotes in each sampled minute.
SIP and BOATS retain separate rows. The counts describe the
venues named on the displayed quote sides in that sample.
[NYSE Arca operational memo](https://www.nyse.com/publicdocs/nyse/markets/nyse-arca/rule-interpretations/2026/Extended_Hours_Trading_%28Arca_Equities%29_%2811.10.2026%29.pdf#page=3) · [Alpaca quote schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

Alpaca's stock-exchange code table arrived on December 4 at
20:46:30.050664 UTC. It lists `B` as `NASDAQ OMX BX`. All
6,703 two-sided quote records in the prelaunch BOATS windows
carried `B` on both sides. The audit preserves that raw BOATS
code and applies the stock-exchange labels only to SIP.
The SIP minute after the reference regular open supplied
34,866 two-sided SPY records and 5,858 for XLF.
[Alpaca exchange-code endpoint](https://docs.alpaca.markets/us/reference/stockmetaexchanges-1) · [Alpaca BOATS feed](https://docs.alpaca.markets/us/docs/historical-stock-data-1)

The archived venue report SHA-256 is
`22f82a1a416da51c937b8490d49eadbef58a6e9c6c5f003d4d6bc5201c4cc767`.
The launch readout is scheduled for Monday at 9:56 a.m.
Eastern. It uses the existing historical archives and delayed
stream frames. It reports the Sunday overnight opening and Monday
4:00 a.m. transition separately. Venue counts are published for each
fully observed receipt cutoff. An incomplete cutoff carries its
coverage status, and a damaged stream archive is reported separately
from the attribution verified in the other stream.

```sh
uv run --no-sync python scripts/audit_overnight_quote_venues.py reference --as-of 2026-12-04T20:47:00Z
```

## Delayed SIP receipt observation

Alpaca documents that the overnight extension reaches its
15-minute delayed SIP WebSocket feed. The December 6 observation uses
SPY and XLF and the same 8:59–9:01 p.m. Eastern event window as the
historical launch check. The collector starts at 9:08 p.m. Eastern,
before the delayed reference and quote windows, and stays connected through
9:16:45 p.m. It retains the subscription acknowledgement, original
inbound frames and UTC receipt times. The replay checks coverage
at the unshifted 9:01 boundary, the 9:16 delayed cutoff and the
capture deadline. It keeps Sunday as the quote event date and
Monday as the related regular session. [Alpaca overnight market data](https://docs.alpaca.markets/us/docs/nms-exchanges-235-overnight-dec-6-2026-faq#market-data)

The private collector is loaded for Sunday at 6:08 p.m. Pacific.
The launch observation is pending.

The December 4 preflight authenticated and Alpaca acknowledged both
quote symbols at 15:29:45.511508 UTC. The retained report SHA-256 is
`0411d54e2ae98a766d0df5e9c1b0e7b35b8e02531f0069d613c43ed4956ebf0d`.
This is subscription evidence. Launch-window quote delivery is
pending. The replay fixture excludes a quote received one microsecond
after 9:16 from that cutoff and includes it at the capture deadline.

### Price bands and trading-status receipts

CTA schedules symbol reference data, trading statuses, and
overnight price-band messages from 8:55 to 9:00 p.m. Eastern.
NYSE Arca's published overnight trading start is 9:00 p.m.
The extended capture subscribes to `statuses` and `lulds` on
the same delayed SIP connection as the quotes. It measures
reference events from 8:54 to 9:01 p.m. Eastern and retains
the original 8:59–9:01 p.m. quote window.
[CTA extended-hours transmission schedule](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=90) · [NYSE Arca overnight price protections](https://www.nyse.com/publicdocs/nyse/markets/nyse-arca/rule-interpretations/2026/Extended_Hours_Trading_%28Arca_Equities%29_%2811.10.2026%29.pdf#page=6) · [Alpaca stock stream schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

The retained December 4 preflight acknowledged the quote,
status and price-band subscriptions for both ETFs at
20:56:33.372446 UTC. Its report SHA-256 is
`2005691d5dc9739f253d77b3231b7021be8b018d33bf81509761432ad80b6cf4`.
The launch verifier will report the received band and status
messages by the 9:15 p.m. delayed opening boundary, the 9:16
p.m. delayed quote cutoff, and the end of grace. A fixture
confirmed that a status message received one microsecond after
9:16 appears only in the later view.

```sh
uv run --no-sync python scripts/observe_overnight_delayed_quotes.py verify
uv run --no-sync python scripts/audit_overnight_quote_rollout.py launch \
  --as-of 2026-12-07T02:16:00Z
```

The historical replay uses completed page receipts to decide when
the archived response is visible. A response that finishes after the
audit clock stays out of that view. A rejected request becomes visible
on its own receipt clock. [Delayed quote recorder](../../scripts/observe_overnight_delayed_quotes.py) · [Boundary tests](../../tests/test_overnight_quote_rollout.py)

### Historical receipt integrity

The historical audit now validates the cutoff, decodes the quote pages,
and hashes the same archived bytes. The delayed SIP comparison checks
that digest before decoding the historical pages. A fixture replaced the
archive between reads. The audit reported the first version consistently,
and the comparison rejected a replacement after its initial check.

New historical captures record both the HTTP response body receipt and
the completed page handoff. Replay first exposes a complete paginated
capture at its final page handoff. Older archives with handoff clocks
still replay. These clocks record local historical retrieval. Original
quote receipt times come from the separate delayed stream.
[Historical audit](../../scripts/audit_overnight_quote_rollout.py) · [Delayed SIP comparison](../../scripts/compare_overnight_delayed_quotes.py)

The December 5 private runtime check reproduced the legacy quote and
venue reference reports exactly. Both installed profiles processed a
two-page fixture with decimal quotes and withheld it until the final
handoff. The five overnight jobs and four other scheduled research jobs
still matched the installed calendars and arguments. The live launch
windows are pending. The private `runtime-preflight-20261205T161216124505Z.json`
receipt has SHA-256
`ad467d747199ee005d1a3ba476a4b7485d5f8f2aba2c6f965d9d1b87df1820ce`.

### December 4 daytime transport check

The installed recorder received two-sided quotes for both ETFs. The
first receipts were 900.047 seconds after the SPY event and 900.045
seconds after the XLF event. The check stopped when both symbols
had arrived. A subsequent historical SIP request over the observed
timestamp range matched all eight captured quote messages. It also
returned an additional XLF event at 15:19:01.488420704 UTC, after the
XLF event observed by the daytime check.

| Retained artifact | SHA-256 |
| --- | --- |
| Daytime raw frames | `d78e35645cbdcb89c301f1a71691626eb641bcdf08721727b75f74c0f30b7e74` |
| Daytime receipt report | `93797091b264c2ffa7859fdebeefd8e73f4f68e88730afc05601e2e0cb25ad56` |
| Later SIP pages | `3f1028ca2480b339aaf01d62a23915e781ea6c3f4b6fdd07aadb609660b39cad` |
| Daytime comparison | `037a46fd53554b6d3c23f0d36cba86fa9ec1fa241d323d236f39c8d0c7ee15d5` |

### The 4:00 a.m. Eastern transition

CTA schedules zero-price messages to clear overnight bands at 4:00 a.m.
Eastern. NYSE Arca starts its early session at that time, while CTA's
regular-hours bands begin at 9:30 a.m. The separate December 7 capture
measures 3:59–4:01 a.m. quote events and 3:54–4:01 a.m. reference events.
It retains raw status and band messages on the delayed SIP receipt clock.
[CTA extended-hours FAQ, Q20–21](https://www.ctaplan.com/publicdocs/ctaplan/CTA_Extended_Trading_Hours_FAQ.pdf#page=5) ·
[NYSE Arca operating hours](https://www.nyse.com/publicdocs/nyse/markets/nyse-arca/rule-interpretations/2026/Extended_Hours_Trading_%28Arca_Equities%29_%2811.10.2026%29.pdf#page=3)

The private job `org.tradingbuddy.overnight-early-session-dec07` is
loaded for 4:08 a.m. Eastern. Its capture deadline is 4:16:45 a.m.
Eastern. The preflight acknowledged quotes, status and price-band
subscriptions for XLF and SPY at `2026-12-05T04:15:17.354296Z`.
The preflight receipt SHA-256 is
`25c4af3541851769e686e3c053c5e9299079daddf4655eb67eb29f74f1259b4b`.
The synthetic replay preserved a pair of zero prices received one
microsecond after the delayed transition and kept it outside the earlier
cutoff. Live clearing-message delivery remains pending.

```sh
uv run --no-sync python scripts/observe_overnight_delayed_quotes.py verify --phase early-session
```

The December 7 follow-up uses the same 3:59–4:01 a.m. Eastern event
window for one historical SIP request for SPY and XLF. Collection starts
at 4:18 a.m. Eastern, after the delayed stream capture ends at 4:16:45.
An archive-only comparison starts at 4:20 a.m. and can wait up to 15
minutes for the historical archive. It compares exact quote identities
and their multiplicities at 4:16 and 4:16:45. The price-band and status
observations continue to use the original stream frames.

```sh
uv run --no-sync python scripts/audit_overnight_quote_rollout.py launch --window early_session --fetch
uv run --no-sync python scripts/compare_overnight_delayed_quotes.py --phase early-session --wait-for-history 900
```

The historical audit writes the selected window separately. The result
of the comparison is retained under `2026-12-07/early-session` in the
private delayed quote archive. The existing morning historical audit
reuses the same historical SIP archive for this window. In the fixture,
one exact match was visible at 4:16 a.m. and the second was received one
microsecond later. Both matched by 4:16:45. The live comparison is
pending. [Historical audit](../../scripts/audit_overnight_quote_rollout.py) · [Comparison fixture](../../tests/test_overnight_quote_rollout.py)

The Mac preflight verified both jobs in launchd at 1:18 and 1:20 a.m.
Pacific. It rechecked the five existing rollout jobs and ran the
two-quote fixture through the installed comparison CLI. The private
`early-session-preflight-20261205T161715663385Z.json` receipt has SHA-256
`7a589fff330863e51fc80cdc79a47dd565f2729d24836d6be1415b695e00982c`.

## Comparison against the later SIP pages

An archive-only comparison counts exact quote messages in the
separate delayed stream and historical SIP receipts. It matches the
event timestamp, bid, ask, sizes, venue codes, tape and conditions.
Repeated messages are counted with their multiplicities. The 9:16
and 9:16:45 comparisons use only stream frames received by each
checkpoint. The historical pages retain their own later retrieval
clocks. The Blue Ocean archive stays separate.

The private comparison is loaded for Monday at 6:53 a.m. Pacific,
five minutes after the historical collector's scheduled start.
If the delayed capture publication or historical SIP archive is still
pending, the comparison checks again every 15 seconds for up to 15
minutes. It only reads the archives.
A provider refusal or an unverifiable stream capture ends the comparison
with an incomplete status. Expiry also returns an incomplete status.
The receipt cutoff for each stream checkpoint stays fixed while the
comparison waits for historical pages.

The fixture added the historical archive after the comparison first
checked for it. The comparison used it once its receipt clock was
visible and preserved the distinction between the delayed cutoff and
the capture deadline. Separate tests exercised expiry and a terminal
refusal. The installed command reported the Sunday capture pending when
run before the observation window. Exercise of the Monday schedule
remains pending.

```sh
uv run --no-sync python scripts/compare_overnight_delayed_quotes.py --wait-for-history 900
```

### Publication of the delayed capture

After closing and syncing the retained frames, the recorder publishes
the capture manifest and a separate receipt for its SHA-256 and local
availability time. Comparison and venue readers check the publication
receipt before opening the manifest or frames. They decode the same
manifest bytes bound by the receipt. A publication timestamp that
precedes capture completion fails verification.

If the recorder stopped after writing the manifest, the capture
`verify` command can verify the frames and restore the missing marker at
the current time. This records the recovery observation and preserves
the exact archived manifest. The comparison only waits for the input.

Both installed runtime profiles exercised the collector, exact-cutoff
reader, later historical comparison and recovery for both phases.
The native checks reverified the seven loaded schedules. The market
captures are pending. The private
`capture-publication-preflight-20261205T203140046839Z.json` receipt has
SHA-256 `e1b9228cccdad3e26082249619cafba14238413a830d46ff0236572c8611ecdc`.

### Publication of the comparison result

Each completed comparison writes a separate receipt with the local
publication time and the exact comparison hash. The archive reader
withholds the result before that clock. At publication it reconstructs
the result from the stream frames and the historical pages visible at
that time. An unchanged retry preserves the first publication clock.

```sh
uv run --no-sync python scripts/compare_overnight_delayed_quotes.py --verify
uv run --no-sync python scripts/compare_overnight_delayed_quotes.py --phase early-session --verify
```

The installed runner passed both synthetic cases at the exact
publication instant and withheld both one microsecond earlier. A
fixture also rejected a publication clock that preceded the
historical page receipt. The two comparison jobs were reloaded at
their original December 7 times, 1:20 and 6:53 a.m. Pacific. The
market comparisons are pending.

The private runtime fixture receipt has SHA-256
`038d7de628f3d5da0f29fe3792a01ffec68f9a70fc14d355c827a6d8dedaced8`.
The launchd verification receipt has SHA-256
`780defe0e0e74bbdaa9fae28c5c6f5df1d60c12c905430a7b99b574dcec3b302`.

### Coverage at each cutoff

The delayed stream marks a checkpoint `observed` when its subscription
covered the start of the delayed window and the capture supports
coverage through the checkpoint. A late acknowledgement or early stop
leaves the checkpoint `partial` and preserves the messages received.
On an interrupted connection, the last verified frame bounds coverage.
The quote comparison uses this coverage separately for each checkpoint.
If a disconnect occurs during the 45-second grace period and the last
verified frame reaches the delayed cutoff, the comparison archives that
cutoff as part of a `partially_compared` result. The capture-deadline
checkpoint is marked `uncompared` and carries its coverage status.
If the disconnect occurs before either checkpoint is covered, the
comparison remains incomplete. The scheduled CLI exits with code 3
for an incomplete capture even when it publishes a partial comparison.
`--verify` can replay that report at its publication time.

Each reference checkpoint reports price-band and trading-status
coverage separately for SPY and XLF. A symbol missing from that
channel's acknowledgement is marked `subscription_unverified`.
An empty message list under complete capture coverage describes the
provider stream observed in the window.

Both installed runtime profiles passed the complete, late subscription,
early interruption and later interruption fixtures for each phase.
They also reproduced the saved subscription preflights. All seven
loaded overnight jobs had their expected calendars. The live windows
remain pending. The private `checkpoint-coverage-preflight-20261205T202653734761Z.json`
receipt has SHA-256
`690653485a763ae67011d4d3d1143329b62a2e1f4ef82bb11acd104053766111`.

## Compare Sunday and Monday historical quote retrievals

The Mac will request the exact 8:59–9:01 p.m. Eastern launch window
at 9:18 p.m. Eastern on December 6, after the delayed stream capture
ends. This adds a separately archived copy of the SIP and Blue Ocean
ATS responses. The existing 9:48 a.m. Eastern Monday retrieval keeps
its original archive. A 10:10 a.m. Monday readout will compare each
feed with its own earlier response, symbol by symbol, and keep the
minutes before and after 9:00 p.m. separate.

The comparison matches event time, prices, sizes, venue codes, tape and
conditions. It counts repeated identical messages individually. A
successfully archived zero-record sample can enter the comparison.
Missing, rejected, or invalid responses leave that feed uncompared.
Each archive becomes visible at its final page handoff. The comparison
records its own later publication time. The two REST retrievals describe
what the provider returned on each query. Sunday's delayed stream
continues to supply the independently observed stream receipt times.
[Alpaca historical quote endpoint](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Nasdaq overnight launch notice](https://www.nasdaqtrader.com/TraderNews.aspx?id=ETA2026-77)

The deployed runtime reproduced the saved prelaunch report and passed
34 overnight tests, including duplicate messages, an empty feed, a
provider refusal and a result withheld before publication. Launchd
confirmed both new triggers and the original Monday retrieval time.
Both new jobs exited cleanly outside their windows. The new receipts
remain pending. The private deployment check has SHA-256
`8ab761fd9b23ab22106702f198131c5e3218d04700d61eafd42f136997aa96c0`.

```sh
uv run python scripts/audit_overnight_quote_vintages.py status
uv run python scripts/audit_overnight_quote_vintages.py verify
```
