# Employment Situation quote-liquidity feasibility

C7 asks whether a scheduled Employment Situation release calls for an
extra liquidity check before a regular-session XLF entry. A future
comparison would keep the decision clock, ordinary risk checks, exits
and costs common. The additional gate would apply only to eligible
release dates. The research question follows Federal Reserve work on
market reactions to macro announcements. New York Fed research also
documents changes in Treasury spreads around announcements. Both
motivate measuring quote quality directly for the ETFs under review.
[Federal Reserve announcement study](https://www.federalreserve.gov/econres/feds/macroeconomic-news-announcements-systemic-risk-financial-market-volatility-and-jumps.htm) · [New York Fed Treasury liquidity study](https://www.newyorkfed.org/research/staff_reports/sr27)

## Scheduled clock and reference date

BLS lists the November 2026 Employment Situation for December 4 at
8:30 a.m. Eastern, or 13:30 UTC. The program samples one minute on
each side of this scheduled time for XLF and SPY using historical SIP
quotes. The second window begins at 8:30 and ends just before 8:31.
The reference is the nearest prior full
Friday without an Employment Situation release. The calendar selected
November 20 because November 27 was an early close. The calendar check
below records the reference day's tracked announcements.
[BLS release schedule](https://www.bls.gov/schedule/news_release/empsit.htm) · [NYSE trading calendar](https://www.nyse.com/trade/hours-calendars) · [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1)

The direct BLS calendar and news-release web pages returned HTTP 403
from the private collector. The calendar entry was reviewed separately
in the published BLS schedule. This supplies the scheduled timestamp.
The first actual news-release receipt and the original historical
market quote receipt times remain unverified. The private schedule observation SHA-256 is
`00d254326c8fd8cdf4344f21948e732e19c0c97e847a7fb912cb2c076bf20dc2`.

### Collector clock preflight

At 13:15:41 UTC the collector made one read-only SNTP query each to
NIST and Apple. The table reports the offsets and uncertainty printed
by the macOS client. These are samples from before the release window.
The capture and replay use the recorded local receipt clock.
[NIST Internet Time Service](https://www.nist.gov/pml/time-and-frequency-division/time-distribution/internet-time-service-its)

| Server | Reported offset and uncertainty | Receipt SHA-256 |
| --- | --- | --- |
| `time.nist.gov` | +11.432 ± 34.118 ms | `e2786bd149c04ff076c867849b8c8d6d08f19b0b95b594df5428ff8c2f3d8ceb` |
| `time.apple.com` | +11.559 ± 5.869 ms | `79acc9b3c77a945020b83f0d5b74afd85a19664f266f0b61509f7beac0870de1` |

The private archive stores the original command output and UTC and
monotonic timing under
`data/quarantine/employment-collector-clock-v1/2026-12-04`.

The same check bracketing the IEX capture returned +12.856 ± 33.558 ms
from NIST and +13.394 ± 6.662 ms from Apple at 13:27:04 UTC. After
capture it returned +13.721 ± 34.156 ms and +13.894 ± 5.185 ms
respectively at 13:31:39 UTC.

| Check | NIST receipt SHA-256 | Apple receipt SHA-256 |
| --- | --- | --- |
| Before capture | `5c3a8079105b52b021e96321def35e0b9e86e596470110dd39e0242e2af82f96` | `dc2583023aea99c9a9cf48a8c4ffae915df46eb3cf5e544a8aabd039458eb916` |
| After capture | `c1cbf841bdab142c52ba248218d2eabfbbcddda000f79afc3ffaa6044e90ebc6` | `54d6ec515048c07ae0d4f6aec73cde563b5a68818bedbbf90565c6b2cba32136` |

## November 20 reference observations

One fully verified SIP response page supplied both symbols. All of
the updates below contained a two-sided, uncrossed quote with positive
displayed size. Median spreads weight each reported update equally.

| ETF | Updates before | Median spread before | Updates after | Median spread after |
| --- | ---: | ---: | ---: | ---: |
| SPY | 3,802 | 0.705 bp | 3,890 | 0.987 bp |
| XLF | 27 | 14.386 bp | 23 | 12.589 bp |

Replay reproduced the reference report. Its SHA-256 is
`4f8b6a1b096318a2041c6da2aaa4660db24ac8f4b58ea7e65db7af16a8e176d7`.
The December 4 SIP request is loaded for 8:48 a.m. Eastern, after the
historical feed delay. This premarket comparison measures source
coverage and spreads. A future regular-session study still needs
multiple release dates, matched controls, verified release receipts
and a frozen liquidity rule.

Replay the reference from the private archive with

```sh
uv run --no-sync python scripts/audit_employment_quote_window.py --reference-only
```

[Quote-window audit](../../scripts/audit_employment_quote_window.py) · [Boundary tests](../../tests/test_employment_quote_window.py)

### Event cadence in the November 20 SIP reference

The original SIP archive supplies exchange event times. In each
minute, the replay counted the one-second intervals with at least
one usable update and the longest gap between such updates, including
the window edges. These measurements use the reported event timestamps.
The original receiver timestamps are unavailable for this download.

| ETF | Seconds with an update before | Longest gap before | Seconds with an update after | Longest gap after |
| --- | ---: | ---: | ---: | ---: |
| SPY | 60 of 60 | 0.943 s | 60 of 60 | 0.940 s |
| XLF | 8 of 60 | 23.120 s | 5 of 60 | 25.733 s |

The event-cadence report SHA-256 is
`52fb1f825107056cd0a6c1088ccf9874164d043acdd9daef63873eb484268fee`.

```sh
uv run --no-sync python scripts/audit_employment_quote_window.py \
  --reference-only --include-event-cadence
```

### Observed December 4 delayed SIP quotes

The scheduled retrieval retained two verified pages. The first page
arrived at 13:48:06.599330 UTC and the last at 13:48:07.319142 UTC.
The counts and spreads below use the SIP event clock. Original receiver
times for the archived quote events remain unobserved.

| ETF | Updates before | Seconds with a usable update before | Median spread before | Updates after | Seconds with a usable update after | Median spread after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SPY | 609 | 46 of 60 | 3.265 bp | 12,150 | 58 of 60 | 1.900 bp |
| XLF | 21 | 6 of 60 | 17.489 bp | 592 | 43 of 60 | 12.215 bp |

All XLF updates were usable. The longest interval between usable XLF
updates, including the minute boundaries, was 21.178 seconds before
8:30 a.m. Eastern and 3.491 seconds after it. The SIP reference and
release-day observations provide one descriptive pair on the same
feed. The separately recorded IEX observations use local receipt
times.

| Retained artifact | SHA-256 |
| --- | --- |
| December 4 SIP archive | `df6f0136ba394331c7345b3a4dd04fd1e989d15403624e4334c4fbbc209ddcd9` |
| Scheduled report | `0c09e8873bb6a44e2457ffb7523ffc3e3c8282e79b6048941d8bc60a8b77fd75` |
| Event cadence report | `abab636cc714e00fee9dc590649acccb3c71f42f4f5e1985b1bc96aa9a424b5c` |

## Live IEX receipt observation

On December 4, the read-only latest-quotes request for SPY and XLF
returned a subscription error for SIP and HTTP 200 for IEX. Both IEX
quotes carried December 3 event timestamps. A separate IEX WebSocket
preflight authenticated and acknowledged both quote subscriptions at
11:00:32.799 UTC. Replay reproduced that acknowledgement from the
original inbound frames. IEX lists 8:00 a.m. Eastern as the start of
its premarket session, which covers the planned quote windows.
[Alpaca latest quotes](https://docs.alpaca.markets/us/reference/stocklatestquotes-1) · [Alpaca stock stream](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data) · [IEX trading hours](https://www.iex.io/resources/trading/trading-hours-holidays)

The IEX observer is loaded to start at 8:28 a.m. Eastern. It saves
the original inbound quote frames and their local receipt times. For
each minute, replay counts event-time updates and the subset actually
received by that minute's end. An interrupted stream leaves a transport
flag in the report. In the fixture, each minute contained two events
and only one arrived by its boundary. Partial evidence remained
inspectable after a recorded connection interruption. The scheduled
IEX capture and historical SIP report use separate archives and give
separate coverage measurements.

The private IEX preflight frames SHA-256 is
`e3d78da2fd7d9b54cf05c3e952580d67b17e00b2b7b62a3cc3574f937b6609fe`.
Replay the acknowledgement with

```sh
uv run --no-sync python scripts/observe_employment_iex_quotes.py verify \
  --attempt iex-c3fab785859e43a0993b94706ee6fd66
```

[IEX observer](../../scripts/observe_employment_iex_quotes.py)

### Local quote receipt cadence

An optional replay of a completed IEX market capture also reports the
number of one-second intervals with at least one usable two-sided quote
update and the longest gap between such receipts, including the minute
boundaries. A burst of two quotes in the same second contributes one
interval. The replay groups updates by local receipt minute and counts
those carrying an exchange timestamp from before that minute. It
describes the arrival of new messages and leaves quote
freshness limits open. A partial connection makes the cadence report
unavailable.

```sh
uv run --no-sync python scripts/observe_employment_iex_quotes.py verify \
  --include-receipt-cadence --attempt ATTEMPT_ID
```

The additional report ties back to the original frames checksum and is
retained separately from the standard capture report.

#### Observed December 4 premarket IEX quotes

The scheduled observer subscribed at 13:28:06.628537 UTC and completed
without interruption at 13:31:10.073618 UTC. The table uses quote
messages received during each local minute. Longest gaps include
the minute boundaries.

| ETF | Before quote updates | Before seconds with a usable update | Before longest gap | After quote updates | After seconds with a usable update | After longest gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SPY | 93 | 21 of 60 | 30.919 s | 1,170 | 54 of 60 | 5.540 s |
| XLF | 0 | 0 of 60 | 60.000 s | 8 | 1 of 60 | 39.433 s |

Two of the eight XLF updates after 8:30 were usable and arrived in
the same second. Their median quoted spread was 37.563 basis points.
SPY had 88 usable updates received before 8:30 and 945 received after,
with median quoted spreads of 2.448 and 2.986 basis points respectively.
Two further SPY events stamped in the after minute were received after
its boundary. Both status subscriptions were acknowledged. The capture
contained zero status messages for either symbol, leaving the exchange
status at the two cutoffs unverified.

| Retained artifact | SHA-256 |
| --- | --- |
| Original IEX frames | `92a2b67f10170a9b9f41d2023613e207c8dc6001952936d1d8e761e7426a1307` |
| Capture manifest | `07a5803e41dd12b7e773c6464ddeff6085ee9d2af81438e125b7ee1bc9b9d97e` |
| Standard report | `834bddfcfcc4f11ef0701b61e0b0107f371c13f77317e93a8f71cace6baeffb3` |
| Receipt cadence report | `8855390e852f4f687780125f7583eba0c5ab323f62ff23716edb9383c4008b58` |

### Trading-status receipts on the quote connection

The observer can request SPY and XLF status messages on the same IEX
connection as their quotes. A live preflight at 12:41:41.921491 UTC
acknowledged both symbols on both channels. The inbound frames SHA-256
is `b4a946efc97469de5a02bea6e0a0a573cb12af64e76c91f17ef30b9b7cf47c56`.
The preflight establishes subscription coverage. Actual trading-status
events remain pending for the market observation.
[Alpaca status messages](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#trading-status)

Replay counts quotes using their original window and uses the retained
status frames to reconstruct the latest visible status at 8:30 and
8:31 a.m. Eastern. In a mixed-frame fixture, the halt was visible at
8:30. The resumption's event timestamp preceded 8:30, but it arrived
one microsecond after the cutoff and first appeared in the 8:31 view.
The quote count still contained just the single quote in the mixed
frame. The earlier quote-only preflight retains its original format.
[Mixed-frame tests](../../tests/test_employment_quote_window.py)

The scheduled capture now requests both channels at its original
8:28 a.m. Eastern start. The deployed observer and cutoff-audit runtime
both reproduced the saved subscription acknowledgement.

New premarket archives publish a timestamped start receipt before
opening the connection. The combined audit gives unfinished
preflights and later attempts their own scope. A damaged manifest
from a later attempt stays outside an earlier reconstructed audit.

## Payroll-series publication receipts

The BLS public data API returned the seasonally adjusted nonfarm
payroll series `CES0000000001`, and FRED returned `PAYEMS`. The two
pre-release responses both ended with October 2026. The BLS response
reached the observer at 11:05:05.393 UTC and the FRED response at
11:05:05.065 UTC. Replay verified both bodies and their target-month
absence. The public API gives us a way to observe a BLS data update
even while the news-release pages return 403.
[BLS public API](https://www.bls.gov/developers/api_signature_v2.htm) · [FRED PAYEMS series](https://fred.stlouisfed.org/series/PAYEMS)

Seven read-only checks are loaded for December 4 from 8:29 through
11:15 a.m. Eastern. Each archives the original body and local receipt
time separately for BLS and FRED. The audit reports whether each
response had the November observation and preserves later changes by
receipt time. A test showed the BLS series arriving before FRED and
kept a later BLS revision out of the earlier view. A failed HTTP
response supplied no payroll observation.

The first successful response containing November would establish when
that value had reached this observer through each endpoint. The exact
start of publisher availability and first news-release receipt remain
unverified. Reproduce the audit without another request with

```sh
uv run --no-sync python scripts/observe_employment_release.py audit
```

The private `employment-release-publications-v1` archive holds the
raw observations. The two preflight receipt SHA-256 hashes are
`91bd0b6b7fd4b4392ac11db40123f078101e2a319652ed81bea680e51b02a57d` for BLS
and `accf29cb2ced510aa37c2c2e452513610ea9312c6fa6defdc3f8cdf3c9cb8a33` for FRED.
[Payroll receipt observer](../../scripts/observe_employment_release.py)

The scheduled 8:29 a.m. Eastern BLS API attempt returned HTTP 503.
The 8:31 attempt returned the November series point at 13:31:07.739645
UTC. The FRED response at 13:31:06.352104 UTC still ended in October.
The first BLS target response SHA-256 is
`f13ee3be3c2694031185ec996c5c1e2cddd670a5192c7729aa3ac0ca81d31fd0`.
The 8:31 FRED receipt SHA-256 is
`8d27c1565a30f45e151942047a04a46c9c3499715633708666307493d5529b1a`.
The 8:45 FRED receipt still ended in October. Its SHA-256 is
`094ac1cd99a787e277911edae25933bf0cc722b468832d7cf02af31ac59a06f8`.
The 9:30 FRED poll first supplied November at 14:30:05.675756
UTC. The series point matched the first observed BLS API reading.
This brackets the local observation between the 8:45 and 9:30 polls.
The first FRED receipt containing November has SHA-256
`c9abbbbf25a49d631cfa9f7120a44c76fa8ed1069e12c40ee7919bbd6771fd84`.

### Employment Situation feed preflight

The production Employment Situation RSS URL returned HTTP 403 at
11:20 UTC. The feed linked from the alternate BLS host returned HTTP
200 and a valid Atom document with the expected feed identifier. All
12 entries were labeled as tests. The newest entry was dated June 30,
2026. A responding government host and the matching feed identifier
were insufficient to establish a production news receipt. The BLS
public data API and FRED collection continue on their existing schedule.
[Production RSS link on the BLS program page](https://www.bls.gov/ces/) · [Alternate BLS feed directory](https://blsmon1.bls.gov/feed/)

Both raw HTTP attempts are archived under `rss-source-preflight` in this
session's private publication archive. The production receipt SHA-256 is
`722d696d63bbbf1d15da28869f93ea0a1bd1d22e9d3d6af3c2109d1f4442f999`.
The alternate receipt SHA-256 is
`bc40d87d44f0f4a5bbc42d902f3bb45bd150ff84ed212d5c9f2009c09a5382d0`.

### Department of Labor post-release copy

The Department of Labor publishes copies of BLS reports after their
release. Its economic-data index identifies the current Employment
Situation PDF. The observer follows that exact public link, records
the index and the PDF as separate responses, and checks the PDF's
report month, issue identifier and embargo line. The copy's local
receipt time establishes when it reached this observer through DOL.
The first receipt from the original BLS news page remains unverified.
[DOL economic-data index](https://www.dol.gov/newsroom/economicdata) · [Observer and replay](../../scripts/observe_employment_news_copy.py)

At 12:22:50.861595 UTC on December 4, the index still linked to
the November 6 publication, issue `USDL-26-1632`, for October 2026.
The PDF reached the observer at 12:22:51.566371 UTC. The retained
attempt SHA-256 is
`efd839228f45df93cc8af9e7fd4d157836ea54149c2fe7fe2a077c630feebed7`.
[November 6 PDF at DOL](https://www.dol.gov/newsroom/economicdata/empsit_11062026.pdf#page=1)

The 13:30:06.530784 UTC index receipt linked to the December 4 issue.
The linked PDF returned HTTP 404 at 13:30:06.679318 UTC. The scheduled
retry received the PDF at 13:31:07.240289 UTC and verified the November
2026 issue `USDL-26-1747` and its 13:30 UTC embargo. Replay at 13:31
UTC still showed the failed retrieval and no verified November copy.
The first successful copy receipt SHA-256 is
`556542fdf7621a225805c87539d5f754f7632b841f11ec5c841477dd5991ae33`.
[December 4 PDF at DOL](https://www.dol.gov/newsroom/economicdata/empsit_12042026.pdf#page=1)

Table B-1 in the retained PDF and the first BLS API response carrying
November agree exactly on seasonally adjusted total nonfarm payrolls
in thousands. The PDF cell is explicitly preliminary. The separate
comparison receipt binds the two original responses and identifies
the table, row and column. Its SHA-256 is
`9ee0543aa9bcca074574d19db789e3e7a60361d30a7e285eedfb31cf07366748`.
[DOL copy, Table B-1](https://www.dol.gov/newsroom/economicdata/empsit_12042026.pdf#page=28) · [BLS public API](https://www.bls.gov/developers/api_signature_v2.htm)

In the synthetic replay, the new link was visible at the scheduled
release cutoff, while the PDF arrived one second later. The earlier
audit recorded the link and the index checksum. The later view
exposed the combined archive checksum once the PDF receipt was
visible. A malformed future attempt and invalid metadata on a
later PDF left the earlier report unchanged. The observer fetches
the target PDF once its catalog link is visible and the scheduled
release time has been reached.
[Receipt tests](../../tests/test_employment_news_copy.py)

The private LaunchAgent is loaded for 8:30, 8:31, 8:45, 9:30, 10:01
and 11:15 a.m. Eastern on December 4. Both the deployed observer and
the cutoff audit reproduced the October baseline. The December checks
retain their own attempts under `employment-news-copy-v1`. The first
scheduled capture was pending at the deployment check.

## Quote receipts at the regular-session decision clock

The C7 feasibility capture will request one IEX response for SPY and
XLF at 9:59:58 a.m. Eastern on December 4 and December 11. Both are full
NYSE sessions. December 11 is the next full Friday, with no Employment
Situation release on the BLS schedule. It is a comparison for this one
announcement type. Other news on either date can affect liquidity.
[BLS release schedule](https://www.bls.gov/schedule/news_release/empSit.htm) · [NYSE calendar](https://www.nyse.com/trade/hours-calendars) · [Alpaca latest quote endpoint](https://docs.alpaca.markets/us/reference/stocklatestquotes-1)

The verifier reads the original response and checks when its bytes
reached the receiver. A response received after 10:00 a.m. supplies no
quotes at that cutoff. For usable regular-session quotes received by the
cutoff, it reports the venue event time, measured age and quoted spread.
The two samples measure availability and quoting conditions. A liquidity
threshold and a broader matched comparison remain unresolved.

The combined report now requires a usable two-sided quote for each
requested symbol before classifying the IEX snapshot as verified. An
on-time HTTP 200 response with an absent, unusable or pre-open quote
has `incomplete_quotes` status and a reason for each affected symbol.
Coverage and age remain separate observations. A same-session quote
from 9:31 a.m. passed the two-sided check in the fixture, and its age
remained visible. A damaged receipt that arrived after the audit
cutoff left the earlier snapshot unobserved. Its checksum failed once
the receipt became visible.

At 11:28:17 UTC the deployed transport preflight returned HTTP 200.
Both quote timestamps came from December 3 and the XLF quote was
unusable. No regular-session sample was due. The private preflight
receipt SHA-256 is
`d1f5b43bd415e1233e84d04b5629dc9014728d25a135ff1c58263cd2c35e6793`.
Both dated capture triggers were loaded for 9:59 a.m. Eastern.
The updated verifier reproduced the archived preflight report.

After a capture, replay the archived response by session date.

```sh
uv run --no-sync python scripts/observe_employment_entry_quotes.py verify \
  --session 2026-12-04
```

[Entry quote observer](../../scripts/observe_employment_entry_quotes.py) · [Cutoff tests](../../tests/test_employment_quote_window.py)

### Pairing the two regular-session observations

The paired view compares December 4 with December 11 only when both
scheduled snapshots have usable IEX quotes for SPY and XLF by their
respective 10:00 a.m. Eastern cutoffs. It retains both receipt hashes
and measures the difference in quote age and spread for each symbol.
The calculation subtracts the December 11 observation from the
December 4 observation. In the fixture, a comparison-day receipt that
arrived a microsecond late left the pair incomplete. An earlier audit
of the eventual valid response still showed the comparison as pending.

```sh
uv run --no-sync python scripts/audit_employment_cutoffs.py \
  --include-dol-copy --compare-entry-quotes
```

The two dates supply one descriptive pair. The coincidence of other
scheduled releases limits causal interpretation.

The deployed audit now includes this view and the DOL-copy view at all
four scheduled triggers. The private preflight retained both dates as
pending. Its receipt SHA-256 is
`eafed4804fcee4b17f2760ff87d7df56b05ad56641f844b4e3922adfd571d12f`.

### XLF in both December 4 IEX requests

The employment observer requests SPY and XLF. A separately scheduled
basket observer requests XLF and the stock tickers in the retained
issuer holdings. The cross-check validates each response against
its own original request and receipt before comparing the overlapping
XLF quote. With two usable XLF quotes received by 10:00 a.m. Eastern,
it compares the nanosecond event timestamps and the four top-of-book
price and size fields separately. It also reports the request and
receipt clocks for both responses.
[Alpaca latest quotes](https://docs.alpaca.markets/us/reference/stocklatestquotes-1) · [Basket quote receipts](2026-12-04-xlf-basket-source.md#prospective-equity-quote-receipts)

The comparison keeps each observer's status. The basket observer can
classify an XLF quote as stale under its five-second diagnostic while
the same quote is still comparable as a record of what the endpoint
returned. The tests also distinguish equal books at different event
timestamps, different sizes at one event timestamp, and a response
that arrived after the cutoff. Responses that had yet to arrive
leave the earlier replay unchanged.

The archive-only check is loaded for 10:04 a.m. Eastern. The private
preflight at the reconstructed 8:50 cutoff reported the comparison
pending and reproduced the existing premarket audit.

```sh
uv run --no-sync python scripts/audit_shared_xlf_quote.py --retain
```

### December 4 regular-session quote receipt

The paired IEX request started at 14:59:58.150140 UTC and returned
HTTP 200 at 14:59:58.433422 UTC. Both quotes were two-sided at the
15:00 cutoff. The receipt SHA-256 is
`608c09cf6b42e20af7bab7019802fbbd88d372b4dfe49af9858b186c789ddbde`.
The December 11 comparison is pending.

| ETF | Quote event UTC | Age at cutoff | Quoted spread |
| --- | --- | --- | --- |
| SPY | 14:59:58.373673981 | 1,626.326 ms | 4.643667 bp |
| XLF | 14:59:58.267196065 | 1,732.804 ms | 3.517411 bp |

The scheduled cross-check confirmed that the basket response contained
the same XLF quote timestamp to the nanosecond and the same bid, ask
and sizes. The basket response arrived 63.376 ms after the paired
response and still preceded the cutoff. The checkout reproduced the
cross-check with SHA-256
`fc07d9b18aed82d8f3551e3c9714e631974451b257ed2e224f2a0b7b04f693c9`.

The collector sampled NIST and Apple on either side of the regular
quote cutoff. The capture uses the original local receipt clock.

| Sample UTC | Server | Reported offset and uncertainty | Receipt SHA-256 |
| --- | --- | --- | --- |
| 14:57:06 | NIST | −0.157 ± 34.897 ms | `73eaee5975a36b87a4df7077d6a10a792b076d8e2013e5442523e6e04725babd` |
| 14:57:06 | Apple | −0.167 ± 5.972 ms | `8318145615e846d1ab3e75e5350f360d37068b6ae68e7fe90d26267dc3e709f7` |
| 15:04:06 | NIST | +0.467 ± 33.480 ms | `241ae76a5fc3c9b48399f2f1b4ad615237a9f2cdd9ca4bfb3845d6938c2c2fb0` |
| 15:04:06 | Apple | +0.678 ± 5.732 ms | `7c69b02c7abebc251b6321fc7b3c49543ebafb52ada4b85b8cee09d122d2245f` |

### Event-time quote context around the entry cutoff

The context audit uses the original IEX snapshot and later IEX
history for the same two ETFs. It queries the full interval from
9:59 to 10:01 a.m. Eastern, with 10:01 excluded. Each second
contributes at most one spread from the latest unambiguous
two-sided book, and an empty second contributes no sample. Each
historical report becomes visible after receipt of the final
page. The history leaves original market quote receipt times
unobserved. [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Context audit](../../scripts/audit_employment_entry_quote_context.py)

| December 4 | Snapshot spread (bp) | Historical median (bp), before → after | Eligible seconds, before → after | Longest historical update gap (ms), before → after |
| --- | ---: | ---: | ---: | ---: |
| SPY | 4.643667 | 2.321596 → 4.030112 | 59 → 60 | 681.863 → 325.978 |
| XLF | 3.517411 | 1.758551 → 1.758551 | 53 → 59 | 1,467.798 → 830.584 |

The snapshot spread exceeded the preceding-minute median for
both symbols. SPY's historical median widened across 10:00.
XLF's median held steady while it had more eligible seconds and
a shorter longest gap. The archived sample spans 17,079 quote
records across three pages. The two scheduled dates share the
same audit clocks and spread rule. December 11 remains pending.
Its historical context collection is scheduled for 10:20 a.m.
Eastern.

At the December 4 replay cutoff of 15:02 UTC, the original
snapshot was visible and both later historical windows were
unobserved. The first complete readout, as of
`2026-12-04T19:12:58.987309Z`, reproduced the original receipt
and all three historical page receipts. Its SHA-256 is
`632bd394a12aac3bd9048d1036eecfd5159cbc75f84658c852143b85d29db995`.

#### Exact matches between the REST snapshot and IEX history

The December 4 REST books for SPY and XLF each have one exact
match in the completed IEX history. Identity includes the
nanosecond event timestamp, top of book, tape and quote
conditions. The history contains no newer quote timestamp for
either symbol by the 14:59:58.433422 UTC REST response time.
It contains 33 newer SPY timestamps and 19 newer XLF timestamps
after that response and strictly before 15:00:00 UTC.
Repeated records at a timestamp count once toward these totals.

These comparisons use historical exchange event timestamps and
the original local REST response time. The later events' local
receipt times remain unobserved for December 4. The audit
becomes available after the last historical response page.
The combined readout reproduced the December 4 result at
`2026-12-04T19:12:58.987309Z` with SHA-256
`de3a3dacb495dbaddf88ddea4ce8024857457be3cf390624ad00d502a760d6cd`.
[Reconciliation code](../../scripts/audit_employment_entry_quote_context.py)

#### December 11 original stream at the entry cutoff

The December 11 readout also checks the existing 45-minute
opening stream after that archive is complete and verifies its
calendar, subscription and raw quote digest. It uses quotes with
events from 9:59 to 10:01 a.m. Eastern and keeps receipts through
10:01:10. Each second contributes a spread only when its latest
unambiguous two-sided book arrived by the end of that second.
The separate REST comparison matches the event timestamp, top of
book, tape and quote conditions. It records the first matching
stream receipt and whether that receipt was visible by the REST
response and by 10:00. A missing match describes the retained
stream window.

In synthetic replay, a matching SPY book reached the stream
after REST returned and exactly at 10:00. An XLF quote with the
same timestamp and a different bid size produced no exact match.
The original December 4 afternoon preflight also exercised the
two-minute spread sampler at its first full interior checkpoint.
The independently verified IEX archive held 23,658 frames. The
minutes on either side supplied 57 and 60 eligible seconds for
SPY and 56 and 54 for XLF. These preflight receipts came from
12:42 to 12:44 p.m. Eastern. The December 11 market capture is
pending.
[Stream replay](../../scripts/employment_entry_stream.py) · [Opening capture tests](../../tests/test_alpaca_stream_probe.py)

The local December 11 job includes both reconciliations in its
existing 10:20 a.m. readout. The retained report ends in
`-with-original-stream-and-rest-history-reconciliation.json`.

### Other scheduled announcements at the entry cutoff

The December 4 calendar check found scheduled releases at the 10:00 a.m.
Eastern quote cutoff on both dates. The receiver starts each request at
9:59:58 a.m. Eastern, two seconds ahead of those scheduled times. Quote
conditions may reflect anticipation before the cutoff. The scheduled
times establish calendar context. Actual publication and receipt times
for these additional releases remain unobserved.

| Session date (Eastern) | Scheduled time (Eastern) | Scheduled time (UTC) | Calendar entries |
| --- | --- | --- | --- |
| December 4 | 8:30 a.m. | 13:30 | BLS Employment Situation |
| December 4 | 10:00 a.m. | 15:00 | University of Michigan preliminary Surveys of Consumers and New York Fed Global Supply Chain Pressure Index |
| December 11 | 9:00 a.m. | 14:00 | New York Fed DSGE Model |
| December 11 | 10:00 a.m. | 15:00 | Census Business Formation Statistics |

The Census calendar was the sole source checked that lists the 10:00
a.m. December 11 release. A future comparison would need a declared set
of calendars and a rule for coincident releases. Keep
December 11 as the scheduled comparison for collecting quote evidence.
Any quote difference between the two snapshots leaves the employment
release effect unresolved.
[BLS schedule](https://www.bls.gov/schedule/news_release/empSit.htm) · [New York Fed December calendar](https://www.newyorkfed.org/research/calendars/i-dec26.html) · [University of Michigan release dates](https://data.sca.isr.umich.edu/fetchdoc.php?docid=79628) · [Census release calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html)

For the first six scheduled 2027 releases, each following Friday has
another announcement in the initial calendar screen. Five have a
separate release at 8:30 or 10:00 a.m. Eastern.
[January–June comparison-date screen](2026-12-04-employment-calendar-design.md)

For the earlier November 20 premarket reference, the New York Fed
calendar lists the final Michigan survey at 10:00 a.m. Eastern and has
no entry at the 8:30 a.m. reference window. That observation covers the
events tracked by this source.
[New York Fed November calendar](https://www.newyorkfed.org/research/calendars/i-nov26.html)

The private publication archive retains these pre-cutoff HTTP attempts
under `comparison-calendars`. The New York Fed, Michigan and Census
documents returned HTTP 200 at 11:31 UTC on December 4 and were checked
from those saved bodies. The local BLS request returned HTTP 403. Its
scheduled time was verified on the public calendar and corroborated by
the archived New York Fed December calendar.

| Receipt | SHA-256 |
| --- | --- |
| New York Fed, December | `513f254069dcb92cc49f12e9669fb99c42d9cfeff643b2ca815d9d5b04ddc079` |
| New York Fed, November | `58d07005eef95facbebfd0582370cac3fd8b3e8301b3af79cfde25c084b9cb9c` |
| University of Michigan | `d771c6c4ce5461d47a185b99b40f70804b0e92a0de27053de40706ae5980df32` |
| U.S. Census Bureau | `06881d9303c949aa4765366a79f9d00aca9bdb3aad8107551fd1078da42d9ebd` |
| BLS request | `f683619b8119e6a3e5f7f48cb5e2ec2ae4fe41ad98f56f93976b8f4a9ffe6809` |

#### December 4 publisher receipts around 10:00 a.m.

The publisher observer uses the issue heading on Michigan's homepage and the
reference month and vintage label in the CSV that feeds the New York Fed's
public chart. The new issue identities are December preliminary results for
Michigan and the November reference month in the December New York Fed
vintage. The vintage label identifies an edition. The first qualifying local
receipt is the first confirmed observation on this collector's clock.
[Michigan Surveys of Consumers](https://www.sca.isr.umich.edu/) · [New York Fed index](https://www.newyorkfed.org/research/policy/gscpi) · [New York Fed chart data](https://www.newyorkfed.org/medialibrary/research/interactives/data/gscpi/gscpi_interactive_data.csv)

Both publishers returned HTTP 200 with their previous issues at preflight.
The observer stores the original bodies, request and receipt times, HTTP
headers when present, and checksums under
`data/quarantine/employment-entry-publications-v1/2026-12-04` in the private
collector. The replay exposes only responses fully received by its UTC cutoff.

| Source | Issue at preflight | Received UTC | Receipt SHA-256 |
| --- | --- | --- | --- |
| Michigan | November 2026 final | 12:58:27.932264 | `3920480821abc92b5fb6165f2c5907c819edf48a3fd9e9d8b2d0e427062ed2bb` |
| New York Fed | October 2026 reference month, November 2026 vintage | 12:58:27.873647 | `83503c23057eef41238ac9ca063fa307715e0ee956aceda3d9edb0a86a85406f` |

At the 9:58 a.m. poll, Michigan served its refresh notice for the
10:00 a.m. release. The replay records this as
`publication_pending_notice` and leaves the December issue unobserved.
It still requires the expected issue heading and results table for
confirmation. The New York Fed response continued to identify the
October reference month and November vintage.

| Source | Received UTC | Receipt SHA-256 |
| --- | --- | --- |
| Michigan refresh notice | 14:58:06.331841 | `5fa68d807fbc905a096a7ea2c97edc262e50c63749adc2de36c30caebffabbf1` |
| New York Fed previous issue | 14:58:06.627353 | `10346984633c4c8d25b5ad54743286aab66bbf0447f449e3a45e180d598190d8` |

The first Michigan December preliminary results arrived at
15:00:02.171188 UTC. The New York Fed still served its previous
issue at 15:00:02.182870 UTC. Neither target issue was observable
at the 15:00:00 UTC quote cutoff from the retained receipts.

| Source | Issue observed in the 10:00 a.m. poll | Receipt SHA-256 |
| --- | --- | --- |
| Michigan | December 2026 preliminary | `0ff3c253c783e2a54840cd786a08e0c14e71322a5c10bc2d8d7d70f80c52a7ca` |
| New York Fed | October reference month, November vintage | `0946cc061990d0d7ba400d33d06f4b43eda2a38b072ea365d22a2e96c8fda302` |

The first New York Fed November reference month in the December vintage
arrived at 15:01:06.126965 UTC. The CSV switched from Excel serial
column labels and four-digit reference years to calendar column
labels and two-digit reference years. The updated parser verifies both
formats and resolves the short reference years using the newest
four-digit vintage year. The retained response SHA-256 is
`bb14f5454e72d8ce664fc5b8aeb7525d5612d1b5ca0fb996be6128ab533316b6`.
[Publisher replay](../../scripts/observe_entry_cutoff_releases.py)

All five scheduled polls completed. The 10:15 a.m. poll reproduced
the first target response body for each publisher. The first local
receipt times remain 15:00:02.171188 UTC for Michigan and
15:01:06.126965 UTC for the New York Fed.

The date-specific observer is scheduled for 9:58, 10:00, 10:01, 10:05, and
10:15 a.m. Eastern on December 4. The study uses these receipts as
publication context. A first receipt after the quote cutoff shows when this
collector received the release and gives an upper bound on when that copy
was published. The exact posting time and any effect on the quote remain
unresolved.

```sh
uv run --no-sync python scripts/observe_entry_cutoff_releases.py audit \
  --as-of 2026-12-04T15:00:00Z
```

#### December 11 publisher receipts

The Census observer uses the current release page's issue date and
reference month. The New York Fed observer uses the dated forecast
listing on the publisher's DSGE archive and verifies its official link.
The archive listing establishes when the collector saw the forecast
listed. [Census release schedule](https://www.census.gov/econ/bfs/release_schedule.html) · [Census current release](https://www.census.gov/econ/bfs/current/index.html) · [New York Fed DSGE archive](https://libertystreeteconomics.newyorkfed.org/dsge/)

Both sources returned HTTP 200 in the December 4 preflight. The December 11
Census job is loaded for 9:58, 10:00, 10:01, 10:05, and 10:15 a.m. Eastern.
The DSGE job is loaded for 8:58, 9:00, 9:01, 9:05, 9:15, and 9:58 a.m.
Eastern.

| Source | Issue at preflight | Received December 4 UTC | Receipt SHA-256 |
| --- | --- | --- | --- |
| Census | October 2026, dated November 12 | 13:01:59.245438 | `463714dd6dec1ec1e7f3fd8add1c1a6a954ac9600c5d59999e082f3464f19e93` |
| New York Fed DSGE | September 2026, dated September 18 | 13:01:59.178810 | `272469614369b7a3577424da7eb3bd3be300d2fc4532b72b3362928092e112c6` |

The combined audit's `--include-entry-publications` view is loaded at all
four scheduled triggers. It replays each source at its own scheduled
release time, the session's quote cutoff, and the audit time. The private
preflight reported all four new issues pending. Its receipt SHA-256 is
`f98a6e03c777a020184fd42ffcc0dae3fa6c3fe5cd5b50cc290912398027575f`.

## Replaying the evidence at each cutoff

The scheduled 8:32 a.m. Eastern audit successfully verified the live
IEX capture. Its reconstruction at 8:30 and 8:31 showed no target
receipt from DOL, the BLS API or FRED. The later audit view included
the DOL copy and the BLS November point. The original BLS news-page
receipt remains unverified. The Nasdaq board replay found no matching
SPY or XLF notices in the retained snapshots. The December 4 delayed
SIP report and both regular-session quote cutoffs were still pending.

The checkout replay matched the scheduled report with SHA-256
`5f76f4c6c9c90f78cf64ab713393ab29674ddd4bbc4a707cbef53efe48fb113d`.
An additional request to the original BLS news page after the release
returned HTTP 403 at 13:35:17.138423 UTC. The request receipt SHA-256
is `a88431cd17ee2cb99c5af3cff77de084e179494d92538cabd0b15e22dde208d4`.
[Original BLS news page](https://www.bls.gov/news.release/empsit.nr0.htm)

The scheduled 8:50 a.m. Eastern audit verified both delayed SIP
archives and reproduced the earlier IEX evidence. FRED still had
no observed November point at that audit. The regular-session
observations remained pending. The checkout replay matched the
scheduled audit with SHA-256
`45a837ed662a9aaeec513f9bf581291fdc8b8e92c3927b994e7e29a50729dbe6`.

The audit reconstructs BLS and FRED availability at 8:30, 8:31 and
10:00 a.m. Eastern on December 4, plus the time of the audit. Each
series keeps its own first local November receipt. The audit also
replays the completed IEX stream and its original frame receipt times,
the fully paginated historical SIP requests, and the two regular-session
IEX responses. Historical SIP page retrieval times leave the original
market quote receipt times unknown. Payroll-series visibility leaves
the original BLS news-release receipt unverified.

The report shows pending evidence and captures due without a visible
receipt. It flags an interrupted IEX capture and declines to choose
among multiple completed market attempts. The archived handshake
preflight does not qualify as the release-window capture. Each source
keeps its own proof and failures.

The deployed audit at `2026-12-04T11:35:47.061427Z` verified one
October-ending receipt each from BLS and FRED and one page of historical
SIP for the November 20 reference. The December 4 market captures and
the December 11 regular-session capture were pending. Replaying that
cutoff reproduced the saved JSON report with SHA-256
`578a357010e1f9c7514b1abcc01d2e5d5ee42ad001364f2c6f4e9e466e4f2695`.

The private scheduler has audit triggers at 8:32, 8:50 and 10:02 a.m.
Eastern on December 4 and 10:02 a.m. on December 11. These jobs read
the existing archives and retain new reports by UTC audit time.

```sh
uv run --no-sync python scripts/audit_employment_cutoffs.py \
  --as-of 2026-12-04T11:35:47.061427Z
```

Use `--include-dol-copy` to reconstruct the separate DOL copy receipts
at these clocks. Retaining that report writes a distinct
`-with-dol-copy.json` receipt.

### Market context at the publication and entry cutoffs

The optional market-context report replays the public Nasdaq halt board
at the release, window-end and regular-entry clocks. It also verifies
the December 4 full-opening IEX archive once the capture finishes. That
section binds the raw frames and manifest and includes the original-bar
cutoff outcome, the status received by 10:00 a.m. Eastern, and the
status in the verified prefix committed by that time. Later status
events are available in the full opening replay.

The integrated check on the retained December 2 archive verified the
capture and reproduced the 29 bars per symbol at 10:00. The opening
bar input remained blocked for missing bars at that cutoff. In the
synthetic integration test, a resumption later than 10:00 stayed
outside the market-context view. Multiple visible opening attempts
left that part of the report unresolved.
[Opening status verification](../../reports/v1-forward-observer-operations.md#direct-exchange-status-receipts-through-the-opening-cutoff) · [Public halt notice coverage](2026-12-04-exchange-status-rehearsal.md#current-public-halt-notices-and-their-receipt-times)

```sh
uv run --no-sync python scripts/audit_employment_cutoffs.py \
  --include-dol-copy --compare-entry-quotes --include-market-context
```

All four existing audit triggers are loaded with the market-context
view. The private preflight reproduced 22 Nasdaq notices and recorded
the regular-entry opening capture as pending. Its receipt SHA-256 is
`a4d67042e46785f79b97fe2344fe1b2ba02cf90b71ae56505997e450445ed278`.

The 10:02 a.m. audit verified the completed IEX archive and kept the
opening bar input blocked at 10:00. Six public Nasdaq halt-board
snapshots were visible by the cutoff, with no matching notices for
SPY or XLF. Direct exchange status remained unverified. The scheduled
report SHA-256 is
`92ecbded65a9ec73120ef6309246daa697ca7880b5e14b360b9e1125a78a1f7b`.
The original parser reproduced that report. The updated checkout
replay recognized the Michigan notice and the new New York Fed format.
The quote, market context, payroll and DOL evidence reproduced exactly.
The installed update retained a separate combined replay at
15:03:50.190272 UTC with SHA-256
`291cb4f4a60d558e1799e9aa4083d858517a8f9c57ab856dce779bdec0adda7f`.

[Cutoff audit](../../scripts/audit_employment_cutoffs.py) · [Receipt tests](../../tests/test_employment_quote_window.py)
