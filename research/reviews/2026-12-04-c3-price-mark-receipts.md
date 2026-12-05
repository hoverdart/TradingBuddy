# SPY price mark receipts for opening-to-late-day research

Gao, Han, Li and Zhou define the opening measure from the prior
session's close to 10:00 a.m. Eastern for SPY. The final half-hour
window runs from 3:30 p.m. through the market close. This audit
tracks the availability of candidate input marks for those clocks.
[Gao et al., Market intraday momentum](https://profiles.wustl.edu/en/publications/market-intraday-momentum/)

## December 4 receipt check

| Mark | Retained evidence |
| --- | --- |
| December 3 official SPY close | State Street's dated close was received at 2:26:20.433107 a.m. Eastern on December 4. |
| December 4 opening-end IEX minute bar | The SPY bar ended at 10:00 a.m. Eastern. Its receipt was 224.659 ms later. |
| December 4 opening-end IEX quote | A two-sided SPY snapshot was received at 9:59:58.433422 a.m. Eastern. |
| December 4 late-window IEX quote | The REST snapshot arrived at 3:29:58.400923 p.m. Eastern, with a two-sided SPY quote. |
| December 4 official SPY close | The issuer observer was scheduled for 6:25 p.m. Eastern. The before-close audit showed it pending. |

The issuer close selector uses the preceding exchange session and
only versions received by the opening checkpoint. The IEX bar
replay binds the original minute to its verified archive. The quote
snapshot preserves both the exchange event and the local HTTP
receipt. The sources retain their own labels and eligibility.
Corporate-action comparability and the eventual price-mark policy
remain open.

The 3:30 p.m. receipt collector starts at 3:29 p.m. Eastern on
December 4 and targets a request two seconds before cutoff. The
read-only audit reruns at 6:40 p.m., after the scheduled issuer
observation. [Issuer close receipts](2026-12-03-spy-issuer-availability.md) · [Opening and late-window audit](../../scripts/audit_c3_mark_receipts.py)

## Corporate-action evidence by the opening cutoff

The check looks for ex-dates and effective dates after the prior
session's close date and through the decision session. This includes
any intervening weekend or holiday. The vendor request uses 366
calendar days of processing-date history and includes incomplete
records. The replay checks the event dates in the response and
retains a separate count for undated records. A paginated snapshot
is visible only after its final page arrives. Alpaca documents that
corporate-action publication can be delayed. [Alpaca corporate-actions documentation](https://docs.alpaca.markets/us/reference/corporateactions-1)

On December 4, the State Street distribution response received at
2:29:19.576965 a.m. Eastern contained no matching December 4
record. The retained Alpaca response arrived at 12:57:30.000930
p.m. Eastern. Its four records supplied no December 4 ex-date or
effective date. The audit presents that response as later evidence.
The price-normalization policy remains open.

A December 7–11 observer is loaded to request both sources at
9:56 a.m. Eastern. A synthetic two-page response completed one
microsecond after the cutoff and stayed outside the original view.
[Receipt tests](../../tests/test_c3_mark_receipts.py)

## Historical quote cadence before both checkpoints

The context sample uses the first four December 2026 sessions
through this audit date. For each session it requests SPY IEX
quotes in the minute before each C3 checkpoint. The audit completed
seven windows across eight verified pages with 34,083 records. The
December 2 opening window required a second page. December 4's
afternoon window was pending at this check. The endpoint supplies
market event times and later page receipt times. The original quote
receipt times remain unknown. [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Cadence audit](../../scripts/audit_c3_quote_cadence.py)

| December 2026 | Checkpoint (Eastern) | Seconds with an unambiguous two-sided update | Longest gap (ms) | Latest event age (ms) |
| --- | --- | ---: | ---: | ---: |
| 1 | 10:00 a.m. | 60 of 60 | 643.136 | 3.274 |
| 1 | 3:30 p.m. | 58 of 60 | 1,511.805 | 160.539 |
| 2 | 10:00 a.m. | 60 of 60 | 494.962 | 5.637 |
| 2 | 3:30 p.m. | 60 of 60 | 1,026.296 | 239.276 |
| 3 | 10:00 a.m. | 60 of 60 | 397.018 | 264.365 |
| 3 | 3:30 p.m. | 59 of 60 | 1,781.820 | 172.375, conflicting books |
| 4 | 10:00 a.m. | 60 of 60 | 681.863 | 240.903 |

The gap includes both ends of the minute. Duplicate copies of one
book at the same timestamp count once. A timestamp with competing
books does not count as an unambiguous update. At the December 3
afternoon boundary, the latest records disagreed on the full book
but agreed on the bid and ask. The audit retains both outcomes and
leaves the C3 price-mark policy open. [Cadence tests](../../tests/test_c3_mark_receipts.py)

On December 4, the latest historical opening event was 240.903 ms
old at 10:00 a.m. The original REST snapshot was 1,626.326 ms old
at the same checkpoint. The historical event occurred about 1.326
seconds after that snapshot response had already arrived. The
difference shows the effect of sampling before the checkpoint. The
historical event's live arrival time remains unknown.

## Trade count at the opening cutoff

The paper screened historical SPY sessions using the full-day TAQ
trade count, with a minimum of 500. The receipt audit measures the
trade counts reported in IEX's first 30 minute bars at the time
those bars became visible. The research protocol still needs a
prospective eligibility definition. [Gao et al., Market Intraday Momentum](https://www.sciencedirect.com/science/article/pii/S0304405X18301351) · [Alpaca minute-bar schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

| December 4 SPY opening evidence | Minutes with a reported count | Trades reported in those minutes |
| --- | ---: | ---: |
| 10:00:00 a.m. Eastern | 29 of 30 | 2,182 |
| 10:00:45 a.m. capture deadline | 30 of 30 | 2,210 |

The stream carried no SPY bar updates in this capture. A synthetic
update that reduced a minute's count changed the later revised
subtotal. The original cutoff kept its first-published count.
An invalid count in a later update flagged that minute in the later
view. [Count receipt tests](../../tests/test_c3_mark_receipts.py)

### Historical SIP trade-count coverage

The December 1–3 SPY snapshots from the existing forward archive
contained all 1,170 regular-session minute counts. The audit
grouped the vendor's `n` field by when each exchange minute
ended. Alpaca applies trade-condition filters in its bar
construction. The resulting SIP bar counts are a separate
measurement from the paper's TAQ screen.
[Alpaca minute-bar construction](https://alpaca.markets/learn/stock-minute-bars) · [SIP archive audit](../../scripts/audit_c3_historical_trade_counts.py)

| December 2026 | Through 10:00 a.m. | Through 3:30 p.m. | Through 4:00 p.m. |
| --- | ---: | ---: | ---: |
| 1 | 71,989 | 455,619 | 548,141 |
| 2 | 58,122 | 388,873 | 463,109 |
| 3 | 55,551 | 406,068 | 476,678 |

The corresponding archive pages arrived at 22:00:10.190360,
22:05:37.802099 and 22:00:11.817294 UTC on those dates. The
whole archive enters the audit after its final page receipt.
Each subtotal describes the minutes in that part of the session.
Only the original IEX frames above supply local receipts at a
live checkpoint. The prospective eligibility rule remains open.
The December 4 SIP archive was pending at this check.

The private report under `data/quarantine/c3-historical-sip-counts-v1/`
has SHA-256 `b9a6cbdb02db207ebca21d4236c4e62b4e11d6da28783596f4bf5845391fe310`.

```sh
uv run --no-sync python scripts/audit_c3_historical_trade_counts.py --as-of 2026-12-04T20:33:00Z
```

### December 1 opening snapshot before the late cutoff

The existing opening preflight also retained a raw SIP page
for the December 1 SPY opening half-hour. It arrived at
15:17:03.240362 UTC (10:17:03.240362 a.m. Eastern). It supplied
71,989 reported trades across all 30 minutes. The later
full-session page matched each of those minute counts. At an
as-of check at 3:30 p.m. Eastern, the opening page was available
and the full-session snapshot was still pending. This gives a
receipt-backed example of an opening subtotal available by the
late checkpoint. The paper's full-day TAQ selection and any
prospective eligibility rule remain separate questions.
[Opening preflight runbook](../../reports/v1-forward-observer-operations.md) · [Same-feed count audit](../../scripts/audit_c3_historical_trade_counts.py)

The private comparison receipt SHA-256 is
`0995b9d517b64856cadd3249e4fcaccf858e49c66d2fa4292a32c3edd7e4642c`.

```sh
uv run --no-sync python scripts/audit_c3_historical_trade_counts.py --compare-first-opening --as-of 2026-12-04T20:33:00Z
```

### December 7–11 opening SIP collection

On each of the five scheduled sessions, a 10:17 a.m. Eastern
read-only request covers SPY's raw SIP bars from 9:30 up to
10:00 a.m. The completed response is bound by its original page
checksum and registered with a separate local timestamp. A
replay exposes the snapshot only after that registration, and
reports whether it occurred by the 3:30 p.m. checkpoint.
[Alpaca historical SIP availability](https://docs.alpaca.markets/us/v1.4.2/docs/market-data-faq) · [Opening SIP observer](../../scripts/observe_c3_opening_counts.py)

The 5:25 p.m. Eastern check compares valid opening-minute
counts with the existing full-session archive if it has
arrived. Missing values remain missing, and a changed count
retains the exact affected minute. The five prospective sessions
are pending. The fixture exercised the capture, a repeated
invocation, the registration cutoff, and an after-close change
to one minute's count.

```sh
uv run --no-sync python scripts/observe_c3_opening_counts.py --session 2026-12-07
```

## Closing auction clocks

State Street lists SPY on NYSE Arca. On a regular session, Alpaca
documents that its `cls` closing-auction orders, including
market-on-close and limit-on-close, are rejected between 3:50 and
7:00 p.m. Eastern. Requests after 7:00 p.m. queue for the next
trading day's closing auction. The exact 3:50 p.m. boundary remains
unverified, so the audit labels only strictly earlier clocks as
before the published boundary. [State Street SPY listing](https://www.ssga.com/us/en/institutional/etfs/state-street-spdr-sp-500-etf-trust-spy) · [Alpaca order documentation](https://docs.alpaca.markets/us/docs/orders-at-alpaca)

| Regular SPY session checkpoint | Eastern time | December 4 UTC |
| --- | --- | --- |
| Source study's late-window start | 3:30 p.m. | 20:30 |
| Alpaca `cls` submission boundary | 3:50 p.m. | 20:50 |
| Arca closing imbalance freeze starts | 3:59 p.m. | 20:59 |
| Arca scheduled closing auction | 4:00 p.m. | 21:00 |

The published clocks leave a nominal 20 minutes between the study's
late-window start and the documented broker boundary. An input needs
to be visible by the chosen decision time. The current session's
issuer close cannot inform a submission before the broker boundary
because its underlying close is later. Arca restricts new market-on-close
and limit-on-close orders during the freeze to those that offset the
imbalance and rejects cancellation requests for those order types.
The broker cutoff therefore matters even while the exchange still
accepts qualifying orders. [NYSE Arca auction schedule](https://www.nyse.com/trade/auctions)

Arca Rule 7.35-E puts the freeze one minute before the scheduled
auction. On December 24 that gives 12:59 p.m. Eastern ahead of the
scheduled 1:00 p.m. close. The audit leaves Alpaca's boundary open
on shortened sessions. The synthetic clock checks cover winter and
summer UTC conversion and the exact regular-session boundary.
[Arca Rule 7.35-E summary](https://www.nyse.com/publicdocs/nyse/markets/nyse-arca/rule-filings/federal-registers/2025/SR-NYSEArca-2025-67%2C_90_FR_43676_%289-10-25%29.pdf#page=3) · [NYSE holiday hours](https://www.nyse.com/trade/hours-calendars) · [Receipt tests](../../tests/test_c3_mark_receipts.py)

Account-level eligibility, fill treatment and operating time margins
remain open for a separately registered protocol. TradingBuddy v0
requires the account to be flat by 3:55 p.m. Eastern.
[Current v0 configuration](../../configs/risk_v0.yaml)

## Quote age and receipt margin

Alpaca's latest-quote API supplies the market event timestamp at
nanosecond precision. The audit measures the quote's age at HTTP
receipt, its age at the checkpoint and the time remaining between
receipt and cutoff. The regular-session calendar determines whether
an event occurred before the open. The previous checker inferred
the open from 30 minutes before each checkpoint, which could
mislabel afternoon quotes timestamped before 3:00 p.m. as premarket.
[Alpaca latest quotes](https://docs.alpaca.markets/us/reference/stocklatestquotes-1) · [Alpaca quote timestamp schema](https://docs.alpaca.markets/us/v1.4.2/reference/stocklatestquotesingle-1)

| December 4 SPY IEX quote at the 10:00 a.m. checkpoint | Timing |
| --- | ---: |
| Age when the response arrived | 59.748019 ms |
| Age at the checkpoint | 1,626.326019 ms |
| Time from response to cutoff | 1,566.578 ms |

The same two-sided quote was visible by the cutoff and had aged
more than a second by then. C3's maximum quote age remains an open
protocol decision. A synthetic 2:59 p.m. quote stayed classified as
a regular-session event while retaining its full age. A separate
response one microsecond after cutoff stayed outside the historical
decision view. The later audit reported the missed receipt deadline.
[Receipt tests](../../tests/test_c3_mark_receipts.py)

## Live receipt pilot at the late checkpoint

The December 4 pilot opens one IEX market-data WebSocket at
3:28 p.m. Eastern and observes the interval from 3:29 through
3:30 p.m. It subscribes to SPY and XLF, the same pair as the REST
snapshot. The report is for SPY. The stream stays open for ten
seconds after the cutoff to count late arrivals. The existing REST
request provides a separate local receipt from the same feed.
[Alpaca WebSocket limits](https://docs.alpaca.markets/us/docs/streaming-market-data) · [Late-checkpoint observer](../../scripts/observe_c3_late_iex_quotes.py)

The collector retains original inbound frames, local receipt times
and a manifest. A quote event must occur before 3:30 p.m. and its
frame must arrive by 3:30 p.m. to appear in the cutoff view. The
report requires a verified subscription covering the full minute
and the observation period after it. A synthetic quote received
exactly at the cutoff qualified. A newer event received one
microsecond later only increased the late count.
[Receipt tests](../../tests/test_c3_mark_receipts.py)

### December 4 original receipts

The stream acknowledged SPY and XLF at 20:28:05.810214 UTC
and retained 14,139 frames. The original archive completed at
20:30:12.005025 UTC. The initial verifier expected the symbol
order used by another collector. Switching the verifier to the
capture's declared symbol order verified the original frames
and checksum.

SPY supplied 18,055 records from the measured minute by the
cutoff. Another 27 records from that minute arrived during the
grace period. All 60 seconds contained an unambiguous two-sided
update. The latest eligible quote event was 93.393 ms old at
the cutoff, and the REST mark was 1,681.671 ms old then.

The exact quote returned in the REST snapshot first appeared
in the stream at 20:29:58.365449 UTC. The REST response arrived
35.474 ms later. The transport comparison matches the event
timestamp and full quote record.

The private `late-stream-v1/verification.json` receipt has
SHA-256 `bfb4f2c85351614b29d918107d8b7b62d960b21c5626d3bf152871928d7094a3`.

```sh
uv run --no-sync python scripts/observe_c3_late_iex_quotes.py verify --session 2026-12-04
```

## Reconciliation across stream, snapshot and history

The December 4 job retrieved the historical IEX pages for the same
SPY minute, verified the original stream archive and read the separate
REST receipt. It matches exchange timestamps, bid and ask prices and sizes,
venues, tape and quote conditions. Repeated copies of an identical
record are counted individually. [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Reconciliation audit](../../scripts/reconcile_c3_late_quotes.py)

Each historical record can match a stream receipt by 3:30 p.m.,
match one during the ten seconds afterward, or remain unmatched in
the captured stream. The latter case leaves its original receipt
time unknown. The REST check records when the identical quote first
appeared in the stream and whether it was present by the snapshot's
own receipt time. A synthetic three-source replay verified both
cutoffs and preserved a later historical match.
[Reconciliation tests](../../tests/test_c3_mark_receipts.py)

The reconciliation uses a separate evidence-check clock. A
historical comparison becomes visible only after its final page
arrives. A two-page fixture kept the historical result out of
the check after page one and reproduced it at the exact receipt
time of page two. The actual terminal page arrived at 4:29:47.915283
p.m. Eastern. A replay one microsecond earlier withheld the historical
comparison. The retained reconciliation receipt has SHA-256
`715a5e62c968a59cc07dc42f4d7bc9f9c7109a40dee2a0bca1353461165f8560`.

| December 4 IEX comparison | Records |
| --- | ---: |
| Historical records matched in the stream by 3:30 p.m. | 17,997 |
| Historical records matched in the stream during the grace period | 27 |
| Historical records with no matching stream copy | 0 |
| Extra repeated copies in the stream | 58 |

The audit requires a stream match for every historical record and a
historical match for each distinct stream record. Extra stream copies
of matched records remain counted as repeats. The REST quote must
match both archives. A missing match yields `source_records_unmatched`
and exit status 3, with the counts and receipt times still available
for review. Synthetic same-timestamp records that differed only in
ask size triggered this result for each source in turn. The December 4
archive still reconciles. All 58 extra stream copies repeat records
present in history.
[Reconciliation tests](../../tests/test_c3_mark_receipts.py)

The latest event in history was `20:29:59.996276024 UTC`.
Its first matching stream receipt was `20:30:00.040659 UTC`,
40.659 ms after the cutoff. The REST quote matched one historical
record and was already visible in the stream when the REST response
arrived. [One-second comparison](2026-12-04-iex-displayed-size.md#what-later-iex-history-can-reconstruct)

```sh
uv run --no-sync python scripts/reconcile_c3_late_quotes.py --session 2026-12-04 --as-of 2026-12-04T20:30:10Z
```

The December 5 recheck retained
`reconciliation-20261205T104418.401874000Z.json` with SHA-256
`5c722e364e1e53c38cf756259d535558c05700d6c0ff8526409b3c0c8b0d96e1`.

### Timing of the dated issuer close

State Street's SPY fund market price section labels its Closing Price as
the primary listing exchange's official close. On December 4, the
responses received at 3:59:28.360630 p.m. and 4:00:06.086287 p.m.
Eastern both still showed the December 3 close. Both had the same
response-body SHA-256. The December 4 close was still unobserved in the
archive at 4:00:53.308072 p.m. Eastern. The first scheduled pilot receipt
at 4:10:06.334818 p.m. Eastern again had the same body and the December 3
label. [State Street SPY fund page](https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy)

The 5:00 p.m. sample again showed December 3. The archive has no
receipts from the planned 4:30, 5:30 or 6:00 p.m. samples. The regular
after-close attempt recorded a connection failure at 6:37 p.m. A
fresh response at 7:05:08.598998 p.m. still showed December 3. The
first verified December 4 receipt remained unknown. Additional
checks are scheduled at 8:05 and 10:05 p.m. Friday and 8:45 a.m.
Saturday, Eastern.

The audit keeps the last verified earlier-date receipt and the first
verified target-date receipt once it arrives. The interval describes
the local observations. Issuer publication and cache refresh may use
different clocks. The decision's `available_at` comes from the first
verified receipt for the date it requires.
[Issuer receipt audit](../../scripts/audit_spy_close_publication.py)

The version check tracks three separate facts about the same page. The
first target receipt fixes when the requested date was first observed.
Each new price for that date carries its own receipt clock. The latest
verified page shows which date the issuer displayed at the most recent
successful check. A failed response leaves the last verified page in
place. An earlier date shown after the target arrived is recorded as a
later stale response. Conflicting target prices received at exactly the
same clock leave that version unresolved.

```sh
uv run --no-sync python scripts/audit_spy_close_publication.py \
  --session 2026-12-04 --include-versions --retain
```

The version receipts use a separate `spy-close-publication-versions-v1`
archive. The original receipt at 7:05 p.m. Eastern reproduced with the
existing report format. At 7:54 p.m. the newest verified page in the
archive still showed December 3, with zero verified December 4 price
versions. A synthetic sequence checked the stale label after the first
target, a later price revision, and conflicting responses at one clock.

The 8:05 p.m. scheduled check exited 0 and recorded a valid issuer
response at `01:05:05.924219 UTC`. It still showed December 3, with the
same body hash as the 7:05 p.m. response. The version audit again found
zero verified December 4 price versions. The Arca close and closing
trade still agreed using the original historical SIP response. The
issuer match remains pending. The version audit receipt has SHA-256
`68747c38be3853c45c41ddde4bc3aa5686c83c96bd09b51f54850c8924645df9`.

The 10:05 p.m. Eastern job also exited 0. The response received at
`03:05:06.198104 UTC` on December 5 still showed December 3 and had the
same body hash as the 8:05 p.m. response. The version audit counted
zero verified December 4 prices at that receipt. The next installed
check is Saturday at 8:45 a.m. Eastern. The 10:05 p.m. version audit
receipt has SHA-256
`d1308ca4d2797c926772c8ebcc7af7d76e8a869cabca027a71d85cd38286b561`.

The collector now preserves selected HTTP cache and validation headers.
The first receipt with the new fields arrived at `03:59:02.058973 UTC`.
It still showed December 3 and repeated the 10:05 p.m. body's hash. Its
HTTP `Date` was `03:59:02 GMT`, and its `Cache-Control` value was
`private, no-cache, no-store, must-revalidate`. The response carried no
`Age`, `Cache-Status` or `X-Cache` header. Those observations establish
the page we received and the cache directives that accompanied it. The
origin's price publication time remains unknown. Earlier receipts remain
readable, and the version audit uses the local receipt time for price
availability. The new version audit receipt has SHA-256
`c18b3e9ea926e4ea50b49423260d7c31cc5696e421a8e9da8d52f78ec1f7bfa0`.
[HTTP caching specification](https://www.rfc-editor.org/rfc/rfc9111#section-5.1)

The CTA Symbol File for the next SIP session arrived at
`01:17:40.618081 UTC`. Its SPY primary market previous close and
consolidated close both agreed with the December 4 Arca official-close
record. The separate State Street receipt was still pending. The CTA
comparison receipt has SHA-256
`9b7c2e3c4d33eda5e230c56d0e8aa9df70318a8daabab2b26558e2d0ef0f0943`.
[CTA dated reference](2026-12-04-odd-lot-quote-fields.md#dated-lot-sizes-and-quote-increments)

```sh
uv run --no-sync python scripts/audit_spy_arca_close.py --session 2026-12-04 \
  --as-of 2026-12-05T01:17:41.024069Z --compare-cta --retain
```

### Exchange close messages and the issuer field

NYSE says Arca sends its official closing price with sale condition
`M` after the core closing auction. The CTS specification gives `6`
to the closing trade and `9` to a listing market's consolidated close
correction. The historical auction check looks for each condition on
NYSE Arca during the first minute after the scheduled SPY close and
reports them separately. A price-equality check requires a single
record for each exchange condition it compares. The issuer comparison
also requires a verified dated issuer receipt. [NYSE Extended-Hours FAQ](https://www.nyse.com/publicdocs/nyse/NYSE_Extended_Hours_Trading_FAQ.pdf#page=4) · [CTS sale conditions](https://www.ctaplan.com/publicdocs/ctaplan/CTS_Pillar_Output_Specification.pdf#page=84)

The December 3 comparison found one Arca closing trade at
21:00:00.212820150 UTC and one Arca official close at
21:00:00.302076287 UTC. The two exchange records and State Street's
dated close had equal prices. There were zero Arca condition `9`
records in the one-minute request. The first matching issuer receipt
arrived the next morning at 07:26:20.433107 UTC. The single historical
SIP page arrived the next afternoon at 21:07:54.556258 UTC. The
retained report has SHA-256
`b7baa50cf1c39158ee8b82e682a6e45ea2db8d9ba07a35af373399dceadac05d`.

The December 4 request returned a single Arca closing trade at
21:00:00.234454416 UTC and a single official close at
21:00:00.334422305 UTC. Their prices matched. The one-minute window
contained zero Arca condition `9` records. The single SIP response
arrived at 21:20:05.624627 UTC. A replay one microsecond earlier
withheld both records. The issuer comparison was still pending in the
7:05 p.m. follow-up, which reused the same SIP page. The original
market-data delivery clock remains unknown. The 4:20 p.m. report has
SHA-256 `344a1e9b3250a016c25f9a50a15d4e75eaf077150ad45baaa1e4943a40c46ea5`.
[SPY Arca close audit](../../scripts/audit_spy_arca_close.py)

### Arca close corrections through 8 p.m. Eastern

The separate historical SIP trade audit uses the scheduled core close
as its inclusive start and 8 p.m. Eastern as its exclusive end. This
covers the regular NYSE Arca Late Trading Session on both reference
days. It checks the complete paginated response, records each page's
local receipt, and selects Arca sale conditions `6`, `M` and `9` from
the returned Tape B SPY rows.
[NYSE Extended-Hours FAQ](https://www.nyse.com/publicdocs/nyse/NYSE_Extended_Hours_Trading_FAQ.pdf#page=5)

| SPY session (Eastern) | SIP pages / trade rows | Arca `6` / `M` / `9` | Arca `9` event clocks (UTC, session date) | Terminal HTTP receipt (UTC) |
| --- | ---: | ---: | --- | --- |
| December 3 | 2 / 14,505 | 1 / 3 / 2 | 21:10:00.000872396 and 23:30:00.000887414 | December 5 03:01:34.792392 |
| December 4 | 3 / 23,490 | 1 / 3 / 2 | 21:10:00.000912824 and 23:30:00.000952255 | December 5 03:01:36.978171 |

On both dates, each `9` record repeated that session's original `M`
price. The additional `M` records shared the same 4:10 and 6:30 p.m.
Eastern windows. Both groups fell beyond the one-minute auction
request. These are event clocks in a historical response. The archive
first became visible at its terminal-page receipt, and the original
market-data delivery times remain unknown. A December 4 replay 1 µs
before the terminal receipt withheld the result. A replay at the
receipt exposed all 23,490 rows.

The private `spy-arca-after-close-trades-v1` trade archives have SHA-256
`dddfbbaa17ced715cc087d85528ce9aba3de7f5b0286c8ae21a32b08ce7def1e`
for December 3 and
`b9dbf2301c531b2ac1cfc4c76e472aefd532b4cdbe9f3832f3954beb44bb79bc`
for December 4. Run the [late-session SIP audit](../../scripts/audit_spy_arca_after_close_trades.py)
against the retained private responses.

```sh
uv run --no-sync python scripts/audit_spy_arca_after_close_trades.py \
  --session 2026-12-04 --retain
```
