# XLF basket-value candidate and source timing

C6 asks whether a long-only XLF entry adds information when the fund's
actionable ask lies below a conservative value range built from its own
holdings. The future comparison would use an unconditional XLF entry
on the same clock and a cash control, with common costs, expiry and
exit rules. Box, Davis, Evans and Lynch distinguish price discrepancies
from the mechanism that corrects them. The direction of the ETF move
remains an empirical question for this candidate.
[Paper](https://doi.org/10.1016/j.jfineco.2021.04.023) · [Claims notebook](../claims.yaml)

## December 4 source check

The issuer exports were received at 09:46:36 UTC, before the proposed
10:00 a.m. Eastern research cutoff. The holdings file was dated
December 2. The NAV history extended through December 3 and supplied
929,445,427 shares outstanding for December 2. The audit paired the
fund shares with the holdings date and failed the separate requirement
for December 3 holdings, the preceding exchange session. This is one
observation before the open. The issuer may refresh the file later.
[State Street XLF disclosures](https://www.ssga.com/us/en/individual/etfs/state-street-financial-select-sector-spdr-etf-xlf)

Of the 80 holdings rows, 77 carried tickers and three lacked one. The
untickered lines were a USD government money-market class, USD cash and
GBP cash. The file also named `XAF FINANCIAL DEC26`, a negative-weight
line in the export. CME identifies XAF as its E-mini Financial Select
Sector futures family. The export's row quantity and weight alone
leave its contract exposure and mark unresolved.
[Issuer holdings download](https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-xlf.xlsx) · [CME product mapping](https://www.cmegroup.com/markets/equities/select-sectors.html)

The SEC's daily disclosure guidance concerns the portfolio holdings
that form the basis of the next NAV. The candidate uses its own
preceding-session date check. The issuer's published 4 p.m.
premium/discount series answers a different timing question. The SEC
also describes how dissemination lag and stale underlying prices can
affect intraday indicative values. An entitled XLF indicative feed and
its publication and receipt history remain unverified.
[SEC disclosure guidance](https://www.sec.gov/about/divisions-offices/division-investment-management/accounting-disclosure-information/adi-2025-15-website-posting-requirements) · [ETF rule release](https://www.govinfo.gov/content/pkg/FR-2019-10-24/html/2019-21250.htm)

An eligibility check before a future registration would need all
component quotes with receipt timestamps, the synchronized XLF ask,
cash and FX marks, a verified futures basis and the remaining net
assets or liabilities. The exit horizon, valuation uncertainty band,
costs and prospective dates remain open. This source check measured
file dates, coverage and identities.

The private `xlf-basket-source-v1` archive retains both raw workbooks,
their receipt times and a derived check. The result SHA-256 is
`5db5d54d70893c5809c1703195fe0b2d621d2ad8c9dff21323974df255ce6d4a`.
Reproduce it with `uv run --no-sync python scripts/audit_xlf_basket_sources.py
--session 2026-12-04 --reuse 20261204T094636172205Z`. Exit `1` reports
that one or more issuer inputs failed the check.

The private observer has two additional December 4 snapshots loaded for
9:25 and 9:59 a.m. Eastern. Each retrieval creates its own archive and
checks the actual receipt times against the 10:00 a.m. cutoff. Those
observations are pending.

## Indicative value symbol and delivery

The trust filing describes a 15-second per-share indicative estimate
during regular trading. ICE's master workbook received December 5
identifies `XLF.IV` with basket `XLF`, channel `GIF`, currency `USD`,
and 15-second GIF and NMS intervals. The workbook separately lists
`XLFI.IV` for the premium-income ETF. MIAX gives `XLF.NV` as the daily
NAV symbol. [Trust filing](https://www.sec.gov/Archives/edgar/data/1064641/000119312526027312/d15107d485bpos.htm) · [ICE master symbol list](https://www.ice.com/publicdocs/data/GIF_Master_Symbol_List.xlsx) · [MIAX product circular](https://www.miaxglobal.com/sites/default/files/circular-files/MIAX_PEARL_Equities_PC_2020_575.pdf#page=3)

Alpaca's historical SIP stock quote endpoint returned 86 records for
`XLF` and zero for `XLF.IV` or `XLF.NV` in the five seconds through
10:00 a.m. Eastern on December 4. Each result came from one complete
request. The probe establishes the stock quote endpoint's coverage for
that window. ICE advertises separate GIF and consolidated Tape B
delivery for indicative values. [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1) · [ICE indicative delivery](https://www.ice.com/fixed-income-data-services/index-solutions/ice-inav-calculation-services)

ICE's historical product supplies end-of-day files through an entitled
download. Its ETP update records carry the feed's send time. Original
subscriber receipt times would need a local capture. Its separate ETP
reference record includes estimated and total cash per creation unit.
The XLF valuation still needs the dated fund-level cash and margin
balances. GIF access for investment analysis and original XLF.IV
receipts remain unverified. [ICE historical feed specification](https://www.nyse.com/publicdocs/nyse/data/Historical_GIF_Client_Spec.pdf#page=10) · [ICE non-display policy](https://www.ice.com/publicdocs/data/ICE_Data_Global_Index_Data_Feed_Non-Display_Policy.pdf)

```sh
uv run --no-sync python scripts/audit_xlf_indicative_sources.py verify \
  --attempt 20261205T162905143132Z
```

Archive-only replay reproduced the source report. The private
`xlf-indicative-sources-v1/20261205T162905143132Z/report.json` has SHA-256
`c00de8941c96e5052840d6d2ac064da5e02cf3dd117adc4b17057a1f97207d4a`.

## Historical equity quote coverage

The timestamp check used the 76 stock tickers in the retained December 2
file and XLF itself. It requested a five-second window ending at the
December 3 10:00 a.m. Eastern cutoff, then repeated the request for the
preceding full minute as a coverage diagnostic. Both requests used the
published ticker text with Alpaca's symbol remapping disabled. The
maximum timestamp was inclusive. The verifier examined the latest
update per symbol within each window and required a positive,
two-sided, uncrossed quote. It retained every response page separately
by feed. [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1)

| Coverage at 10:00 Eastern | SIP | IEX |
| --- | ---: | ---: |
| Equity constituents with a two-sided update in five seconds | 72 / 76 | 38 / 76 |
| Equity constituents with a two-sided update in one minute | 76 / 76 | 75 / 76 |
| Fully verified pages in the full-minute request | 3 | 2 |

XLF had a two-sided update in both feeds and both windows. The four
SIP names missing from the short window had earlier updates in the
same minute. Their latest quotes were about 5.3 to 23.7 seconds before
the cutoff. The longer IEX window left FDS without an update. The two
requests returned identical rows over their overlapping five seconds,
including 1,802 SIP records and 615 IEX records. An update count covers
the requested interval. An existing quote may have last changed before
that interval.

The holdings file was retrieved December 4 and original quote receipt
times are unknown. The five-second and one-minute counts describe
historical event coverage. The money-market, USD and GBP lines and the
December XAF position remain outside both stock quote requests. The
candidate still needs synchronized point-in-time evidence across those
inputs and the equity basket.

The private `xlf-basket-quote-coverage-v1` archive retains four complete
requests. Run `uv run --no-sync python scripts/audit_xlf_basket_quotes.py
--session 2026-12-03 --issuer-session 2026-12-04
--issuer-attempt 20261204T094636172205Z`; append `--minute-context` for
the full minute. The results have SHA-256 hashes
`912d1a9a877c49364759851099ad147f7f118e30e748da2c46c8c94ef4c0eb9d`
and `f4b8a1f5f87862c520f3e39029694928cd1accf42679794a6d1a4f5e3f3aca16`
respectively. The clock and freshness policies for a future experiment
remain open.

## Prospective equity quote receipts

The December 4 employment observer has an independent IEX request for
SPY and XLF at the same cutoff. The shared XLF comparison checks when
each response arrived, the quote event timestamp, and the displayed
prices and sizes. The comparison preserves the basket's own coverage
and aging checks.
[Shared XLF quote comparison](2026-12-04-employment-quote-window.md#xlf-in-both-december-4-iex-requests)

One Alpaca request now asks for XLF and all equity tickers in the
latest holdings receipt available when the request starts. The observer
records the full response receipt time and binds the raw body to the
exact holdings receipt and IEX request. The five-second comparison
requires a two-sided quote with positive depth and a response received
by the cutoff. The holdings also have to match the preceding exchange
session for the equity cohort to qualify.
[Alpaca latest quotes endpoint](https://docs.alpaca.markets/us/reference/stocklatestquotes-1)

On December 4 at 10:45:15.640 UTC, a read-only preflight requested 77
symbols from the December 2 workbook, including XLF. Alpaca returned
all 77 in one response, received 479.034 ms after the request started.
At receipt, 52 quotes were stale and 25 were unusable. The workbook
was one session older than required. An independent replay reproduced
the counts from the saved response. This preflight establishes batch
size and local receipt handling. The market-cutoff observation is
scheduled to begin around 9:59:58 a.m. Eastern.

The private `xlf-equity-receipt-v1` archive holds the preflight under
`20261204T104515586788Z`. Its raw receipt SHA-256 is
`cee302e59e72116147e1d18a4ceacfe474f847b7512742911ee7d03f6e7bf98e`.
Reproduce the report without another request with
`uv run --no-sync python scripts/observe_xlf_equity_quotes.py verify
--session 2026-12-04 --preflight-attempt 20261204T104515586788Z`.

In the fixture, a response at the cutoff qualified both names. The
same body received one microsecond later supplied zero qualifying
quotes. A newer holdings file arriving after the request left the
original cohort binding intact.
[Observer](../../scripts/observe_xlf_equity_quotes.py) · [Tests](../../tests/test_xlf_basket_sources.py)

## Non-equity identifiers and valuation units

CME's product report maps the workbook ticker `IXAZ6` to `XAFZ6`.
It specifies a $250 multiplier per index point. XLF's September 30
schedule reported 455 long contracts expiring December 18, 2026. The
December 2 workbook quantity of 113,750 exactly matches 455 × 250. This
supports a scaled-quantity interpretation. The position direction and
contract count for December 2 still need same-date evidence. The daily
file's negative weight supplies insufficient evidence of direction. The
filing accounts for broker cash and variation margin separately from
contract exposure, so the basket also needs the dated margin and cash
balances. [XLF annual filing](https://www.sec.gov/Archives/edgar/data/1064641/000119312526486045/d148413dncsr.htm) · [CME symbol mapping](https://www.cmegroup.com/reports/cme-equity-sector-products-report.pdf) · [CME contract multiplier](https://www.cmegroup.com/trading/equity-index/e-mini-s-and-p-select-sector-futures-faq.html)

State Street's November 30 class table puts `SSOXX` and CUSIP
`857492466` on the Government Money Market Fund Class G row. The
December 2 XLF workbook uses `924QSGII3` and gives the holding no
ticker. The annual filing reports a Class G position in September.
The December identifier mapping and applicable NAV remain unresolved.
[State Street class table](https://www.ssga.com/library-content/products/fund-docs/cash/us/related/supplemental-document/combined-stt-and-ssga-qii-2026-us-en-cash.pdf)

The Federal Reserve's daily GBP/USD observation reflects noon New York
and appears in a later weekly release. The Bank of England says its
dealer inputs arrive in the late afternoon in London and are published
on a later business day. Both are daily references. A synchronized
GBP/USD mark and a contemporaneous `XAFZ6` mark remain open for the
10:00 a.m. Eastern calculation.
[Federal Reserve H.10 methodology](https://www.federalreserve.gov/Releases/H10/hist/) · [Bank of England publication timing](https://www.bankofengland.co.uk/statistics/faqs)

The private `xlf-basket-non-equity-v1` archive preserves the class-table
PDF and its retrieval receipt. The unit comparison uses the retained
December 2 workbook and the dated filing and CME figures transcribed
with source links. Reproduce the check with `uv run --no-sync python
scripts/audit_xlf_non_equity_units.py --issuer-session 2026-12-04
--issuer-attempt 20261204T094636172205Z`. The comparison receipt SHA-256
is `35044004a8e0b3e21984223a0c26bd26f678ed64362088e5f951d7b1853282a1`.

## Can XLF holdings weights recover the money-market NAV?

The September 30 schedule carried 66,088,400 Class G shares at
$66,088,400. The trust's valuation policy uses the underlying fund's
published NAV. The Class G prospectus names `SSOXX` and describes a
stable $1.00 NAV objective. State Street's public page for a separate
share class displays the transaction NAV and its daily market-based NAV
as distinct figures. The December workbook identifier still needs a
direct mapping to Class G and its dated published NAV.
[XLF annual filing](https://www.sec.gov/Archives/edgar/data/1064641/000119312526486045/d148413dncsr.htm) · [Class G prospectus](https://www.sec.gov/Archives/edgar/data/1107414/000119312526191857/d135660d497k.htm) · [Select Class NAV definitions](https://www.ssga.com/us/en/institutional/cash/state-street-institutional-us-government-money-market-fund-select-class-gvsxx)

The December 2 holdings workbook has weight and quantity columns and
provides no per-unit NAV. Multiplying its weights by the same-date
published XLF net assets, then dividing by the disclosed quantities,
implies $0.995021 per money-market unit and $0.995063 per U.S. dollar
of cash. The cash line provides a control with known units. If both
lines are valued at $1 per unit and each weight is rounded to the
nearest displayed decimal place, the compatible common denominator
ranges from $53.426485 billion to $53.426754 billion. The published
net assets are $53.160650 billion. The calculation shows the published
net assets are unsuitable for recovering the mark from these weights.
The workbook's weight denominator and Class G NAV for December 2
remain unverified.
[State Street holdings workbook](https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-xlf.xlsx) · [State Street NAV workbook](https://www.ssga.com/library-content/products/fund-data/etfs/us/navhist-us-en-xlf.xlsx)

The private `20261204T094636172205Z-weight-denominator.json` comparison
records both December 4 receipt times, inputs and calculations. Its
SHA-256 is `a508e68a39b73f52a18e327d571653a58bf427a50ba50c366169194761752d94`.

### Daily transaction NAV source check

State Street's public Select Class workbook identifies `GVSXX` and
CUSIP `857492185`. Its December 3 row reports transaction NAV `$1.00`
and market-based NAV `$1.0` in separate columns. The file was received
on December 5 at `16:23:36.428860 UTC`. The analogous issuer URL for
Class G (`SSOXX`, CUSIP `857492466`) returned HTTP 404 at
`16:23:36.342541 UTC`. The check covers that URL. The Class G NAV and
the link between Class G and the XLF holdings identifier remain open.
[Select Class daily workbook](https://www.ssga.com/library-content/products/fund-data/cash/us/navhist-us-en-gvsxx.xlsx) · [Class G prospectus](https://www.sec.gov/Archives/edgar/data/1107414/000119312526191857/d135660d497k.htm)

The audit checks the ticker and CUSIP in the workbook, the two NAV
columns, the required prior exchange session and the HTTP receipt
clock. In fixtures, a Select Class workbook could not clear the Class
G input. A Class G file received one microsecond after the cutoff also
left it open. A matching Class G row received at the cutoff cleared the
NAV source check.

```sh
uv run --no-sync python scripts/audit_xlf_money_market_nav.py verify \
  --session 2026-12-04 --attempt 20261205T162335530103Z
```

The archived and replayed reports matched. Exit `3` records the unmet
NAV source requirement. The private report under
`xlf-money-market-nav-v1/2026-12-04/20261205T162335530103Z` has SHA-256
`247723a0abf76d9c6dbfa44351bb0078191f306f90c19e7f357b6c18c42e5325`.

## Creation-unit files and fund balances

State Street directs authorized participants to a credentialed SFTP
service for creation baskets, cash-in-lieu and balancing cash. The trust
filing describes the standard NSCC file as a pre-open deposit list
published for one creation unit. The list can reflect anticipated
portfolio changes, and the cash component can include security
substitutions and an amount that reconciles the deposit with creation-unit
NAV. DTCC also describes a full-fund holdings product for some ETFs.
Current XLF coverage for that product and receipt of a December 4
creation-unit file remain unverified.
[State Street authorized-participant resources](https://www.ssga.com/us/en/institutional/resources/authorized-participants) · [Select Sector SPDR Trust filing](https://www.sec.gov/Archives/edgar/data/1064641/000119312526027312/d15107d485bpos.htm) · [DTCC portfolio service](https://www.dtcc.com/products-and-services/data-services/corporate-actions-reference-data/etf-portfolio-data-service) · [DTCC data overview](https://www.dtcc.com/-/media/Files/Downloads/Data-Services/dtccdata/Exchange-Traded-Funds-Data-Overview.pdf#page=1)

The private `xlf-basket-non-equity-v1` archive now holds the State
Street access page and the DTCC service page, received at 10:39:46
and 10:40:27 UTC on December 4. Both response digests were verified.
The archived pages describe access and file scope.

The readiness check now requires a fund disclosure for XLF holdings,
shares outstanding, futures positions and cash and margin. The
money-market line requires the identified share class's published
transaction NAV. A fixture gave a creation-unit file and a shadow NAV
valid source receipts and the required date. They left the related
inputs unresolved. A later-received fund balance cleared the cash
requirement only after its receipt became visible. A subsequent
correction to the fund balance still blocked the check.
[Readiness tests](../../tests/test_xlf_basket_readiness.py)

## Prospective GBP/USD quote observation

A public Live-Rates preflight on December 4 returned one two-sided
GBP/USD observation with a provider timestamp of `10:02:18.793Z`.
The response reached the observer at `10:02:20.664779Z`, an observed
age of 1,871.779 ms. The verifier saved the original response and
rebuilt the result from its checksum. This broker-stream quote is
indicative and records one provider's timestamp. The December 3
tick archive remains unverified.
[Live-Rates REST API and timestamp schema](https://github.com/Live-Rates/live-rates.com#rest-api)

One read-only December 4 request is scheduled to start two seconds
before 10:00 a.m. Eastern. The observer checks that the GBP/USD quote
was at most five seconds old at the cutoff and that the whole HTTP
response was received by the cutoff. This is a comparison to the earlier
equity coverage window. A replay fixture retained a response that
arrived one millisecond after the cutoff and classified it as late.
The market-time observation is pending.

The private archive is `xlf-fx-receipt-v1`. Replay the raw preflight with
`uv run --no-sync python scripts/observe_xlf_fx_quote.py --preflight
--reuse 20261204T100220664779Z`. Separate futures, money-market and
balance-sheet evidence remains necessary for the complete basket.

## Exact-contract quotes and basket readiness

CME marks its public futures quotes as delayed by at least ten minutes.
The public page therefore misses the five-second comparison window.
Databento documents CME Globex `MBP-1` with best bid and offer, an
event timestamp and a capture-server receipt timestamp. The deployment
has no configured CME or Databento credentials. A decision-time
`XAFZ6` quote and its local receipt remain unverified.
[CME public quote timing](https://www.cmegroup.com/trading/about-quotes.html) · [Databento CME dataset](https://databento.com/docs/datasets/glbx-mdp3) · [Top-of-book schema](https://databento.com/docs/schemas/mbp-1)

The offline basket check requires locally received quotes from one
declared feed per instrument. The quotes cover XLF, the underlying
equities, `GBP/USD` and the exact futures contract. It also requires
verified preceding-session holdings, shares outstanding, futures
position, money-market NAV and cash and margin evidence. The caller
supplies the maximum quote age. The tests used the earlier five-second
comparison window. The future experiment's window remains open.

The fixture cleared when all receipts were available. A next-contract
quote, a delayed reference, a crossed quote and conflicting updates
each left the exact-contract requirement unresolved. A valid final
receipt arriving one millisecond late left the result at the original
cutoff identical to the result with that receipt absent. It cleared
at the next observation under the same age limit. Missing cash and
margin evidence remained an independent blocker.
[Basket readiness tests](../../tests/test_xlf_basket_readiness.py)

A preflight using evidence already retained for the planned December 4
cutoff found December 3 shares outstanding. The December 2 holdings
were too old for that session. The earlier GBP/USD quote was stale by
the cutoff, and no local `XAFZ6` or equity quote was available in the
preflight. The futures-position, money-market NAV and cash and margin
references were also unresolved. This was an assessment of the archive
before the scheduled market-time observations. Its private receipt
SHA-256 is `27a912f531839d11ffcf5bce825ba3c40c0d18210e8690c6710c0a59eeae4532`.

## Combined cutoff audit

The audit verifies the raw IEX and GBP/USD receipts against one
10:00 a.m. Eastern cutoff. It uses the exact issuer attempt pinned
by the IEX request and checks shares outstanding from that attempt
independently. When the IEX receipt is unavailable, the audit uses the
latest issuer holdings it can verify by the cutoff. A missing or
damaged source leaves its own status in the report. Before the cutoff,
the scheduled observation is marked pending.

The audit distinguishes the market cutoff from the time it runs.
The holdings selector filters on each workbook's receipt time before
checking its contents, even when the attempt began earlier. The
combined replay also waits for equity, NAV and FX receipts to reach
the audit clock before inspecting their contents. Synthetic checks
reproduced the earlier holdings selection despite a later damaged
workbook and exposed damaged equity and NAV evidence only when
their receipts became visible. An available receipt can still be late
for the market cutoff.

The December 4 preflight replayed 77 equity rows and the earlier
indicative GBP/USD quote. It verified 934,095,427 shares outstanding
dated December 3. The equity cohort came from December 2 holdings,
and market-cutoff coverage for both quote inputs was pending. The
exact futures quote and position, money-market NAV, and cash and margin
remained unobserved. The combined preflight receipt SHA-256 is
`ff1ae3eb3b4e03d1cb80f771913e39aae577c3ac97df03ed069e55255b69b55e`.

The December 4 audit is loaded for 10:02 a.m. Eastern, after the input
jobs. The audit records when its own result became available and
keeps the market cutoff fixed at 10:00 a.m. Eastern. It reads retained
files only. Reproduce the preflight with

```sh
uv run --no-sync python scripts/audit_xlf_cutoff_inputs.py --session 2026-12-04 \
  --preflight 20261204T104515586788Z 20261204T100220664779Z
```

Omit `--preflight` to assess the scheduled session. Results are written
under `xlf-cutoff-inputs-v1` in the private archive.
[Cutoff audit](../../scripts/audit_xlf_cutoff_inputs.py) · [Source tests](../../tests/test_xlf_basket_sources.py)

### Observed December 4 cutoff

The final issuer run received the December 3 holdings at
14:59:05.386270 UTC and the December 3 share count of 934,095,427
at 14:59:05.555561 UTC. The IEX quote request pinned that holdings
attempt. Its response arrived at 14:59:58.496798 UTC with all
78 requested symbols. XLF and 44 of the 77 equity constituents
had qualifying two-sided quotes at the five-second cutoff. The
other 33 constituent quotes were stale. On the issuer's published
fund-weight scale, the qualified equities accounted for 72.890008
percentage points and the stale equities accounted for 26.924712.

The indicative GBP/USD response arrived at 14:59:58.713376 UTC
with a two-sided quote 2,134 ms old at the cutoff. The full
basket remained blocked by stale equities and unobserved futures
quote, futures position, money-market NAV, and cash and margin.
The checkout reproduced the scheduled 10:02 a.m. Eastern audit.

| Retained artifact | SHA-256 |
| --- | --- |
| December 3 holdings | `8935451ac2fcbe953276652465baacf6df64f68ecb245a7df6d30aa84bba8341` |
| December 3 shares outstanding | `6655ef7340b6d5b567f4d5541fc5b8482253fce0cb8d82ee8a9d438bd8f40a02` |
| IEX basket quote receipt | `e9d6f68ab6eb97512ec020e9110d50ecc0ec205e717a5cf1ae93c60ad48dd67b` |
| Indicative GBP/USD receipt | `c9b0f6e18b8e39549bf0877a8e850a763b6f3cf73abb30718e97d421abc3413f` |
| Scheduled cutoff audit | `74ae30a466d131e796b95270a0874d37aa17d2647d9e43eeb3b571b7aa92f67a` |

### Matching the live snapshot to later IEX history

The comparison reuses the exact December 3 holdings receipt pinned by
the live quote request. It looks for each observed IEX book at its
nanosecond event timestamp in the later one-minute IEX history. It
checks bid, ask and sizes and records missing timestamps, conflicting
books and quotes older than the requested window. For each constituent
it counts newer historical events by the recorded request, response
and cutoff clocks. Those counts use vendor event timestamps and leave
the original availability of the historical events unresolved.
[Timeline comparison](../../scripts/audit_xlf_equity_quote_timeline.py)

The SIP and IEX one-minute coverage results use the same holdings and
cutoff. Each feed is retained separately. The live book comparison
uses only IEX.

The December 4 history returned two verified pages per feed. The
later IEX archive matched 75 of 77 constituent books at the exact
snapshot event timestamp. L and MSCI had conflicting records at that
timestamp. L differed in ask price and size, and MSCI differed in ask
price. XLF itself matched. No constituent had a strictly newer
historical quote event timestamp by the local response clock.
Twenty-three had newer event timestamps after the response and by
the cutoff. Five of those made the historical five-second coverage
higher than the live snapshot's 44 qualifying constituent quotes.

| December 4 constituent coverage | IEX | SIP |
| --- | ---: | ---: |
| Usable latest event in five seconds | 49 / 77 | 74 / 77 |
| Usable latest event in one minute | 75 / 77 | 77 / 77 |
| Conflicting latest event in one minute | 2 | 0 |

| Retained artifact | SHA-256 |
| --- | --- |
| IEX history, received 15:16:45.720411–15:16:48.077501 UTC | `14f99db40d8ba328ada5f85dce2d477ca21a24a61d376eb4febacf48c08489e7` |
| SIP history, received 15:16:35.099779–15:16:38.663907 UTC | `1d1483e70515e159f567f7615a958384c142f661d4c5b5df1f376052fb05fe9e` |
| One-minute coverage report | `448e1300c0a013d0c05478ee58459707cfbcfff05bd6ff81934bd66c35a91414` |
| Same-feed snapshot comparison | `51ac78190464b25c4f43f6e0ae2df1bb00fb5cbe457ed6c67d9ad7030a3624cb` |

```sh
uv run --no-sync python scripts/audit_xlf_basket_quotes.py --session 2026-12-04 \
  --issuer-session 2026-12-04 --issuer-attempt 20261204T145905310597Z --minute-context
uv run --no-sync python scripts/audit_xlf_equity_quote_timeline.py --session 2026-12-04 --retain
```

IEX describes its TOPS timestamp as the time of the event that
triggered a book update. The exchange's HIST download page currently
reports direct packet downloads unavailable. The collector received
HTTP 403 from the HIST index at 15:10:53.320049 UTC, with receipt
SHA-256
`84e567c67a2692d37efc1456fef8e22978ef05a72280a7cafc063a9fdc8e4a5f`.
The Alpaca comparison therefore uses the vendor's own records
throughout. [IEX TOPS specification](https://storage.googleapis.com/assets-bucket/exchange/assets/IEX%20TOPS%20Specification%20v1.66.pdf#page=16) · [IEX HIST download](https://iextrading.com/trading/market-data/index.html)

### Comparing constituent coverage at the two clocks

The paired audit uses the same 77 constituent equities and the
published weights in the holdings receipt pinned by the live request.
All views use the same five-second freshness floor at `14:59:55 UTC`.
For each historical feed, the audit stops at the live snapshot receipt
and again at the `15:00:00 UTC` cutoff, using vendor event timestamps.
XLF itself qualified in every view and is outside the constituent counts
and weights.

| Quote evidence | Latest allowed event (UTC) | Qualifying constituents | Published fund-weight points covered |
| --- | --- | ---: | ---: |
| Live IEX snapshot | 14:59:58.496798 | 44 / 77 | 72.890008 |
| Historical IEX at snapshot receipt | 14:59:58.496798 | 44 / 77 | 72.890008 |
| Historical SIP at snapshot receipt | 14:59:58.496798 | 49 / 77 | 85.312139 |
| Historical IEX at cutoff | 15:00:00 | 49 / 77 | 75.528252 |
| Historical SIP at cutoff | 15:00:00 | 74 / 77 | 99.005113 |

The two IEX views at the snapshot receipt agreed on the exact set of
qualifying equities. By the cutoff, SIP had a qualifying event for
32 of the 33 stale live IEX constituents. Across the two historical
feeds at 10:00 a.m. Eastern, 47 constituents qualified on both,
27 only on SIP, two only on IEX, and one on neither. The three missing
in SIP accounted for 0.809607 published fund-weight points. The
five-second SIP history covered more of the basket on this date, with
incomplete constituent coverage and unknown original availability.

The paired comparison became available at `15:16:48.077501 UTC`,
when the final IEX page arrived. Replay 1 µs before that clock withheld
the comparison. The audit binds each feed's digest and page timestamps
to the bytes it decodes. The new `feed-coverage-comparison.json` receipt
has SHA-256
`1a68352cce0cea614357024a513f833867163b11f2f0c9a2f713ac8c4c9c5edc`.
The original snapshot comparison reproduced with its existing digest.

```sh
uv run --no-sync python scripts/audit_xlf_equity_quote_timeline.py \
  --session 2026-12-04 --compare-feed-coverage --retain
```

## Pre-cutoff holdings refresh and the money-market filing clock

The scheduled 9:25 a.m. Eastern refresh received holdings at
14:25:05.633014 UTC and NAV history at 14:25:06.188988 UTC. Both
workbook bodies matched the copies received at 11:50 UTC byte
for byte. Replay confirmed the December 3 holdings and 934,095,427
shares outstanding for the same preceding session. The latest
eligible holdings receipt at 14:25 specified 78 stock symbols,
including XLF. The issuer audit report SHA-256 is
`d9e5405a348fc3653be64f149181052cf75c47c3a81d087a55ecfd8a377ebc83`.

The next issuer request returned holdings dated December 3 at
11:50:48.999 UTC and the matching shares-outstanding file at
11:50:49.152 UTC. Both preceded the December 4 decision cutoff. The
deployed selector verified a 78-symbol IEX request cohort, including
XLF, and the December 3 count of 934,095,427 fund shares outstanding.
The December 3 cohort added `RKT` to the 77-symbol December 2 request.
The workbook still lists `IXAZ6` and the money-market identifier
`924QSGII3`. The exact futures position and mark, the money-market
identifier mapping and NAV, and cash and margin remain unverified.
[Issuer holdings](https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-xlf.xlsx) · [Issuer NAV history](https://www.ssga.com/library-content/products/fund-data/etfs/us/navhist-us-en-xlf.xlsx)

The capture now chooses the newest eligible holdings date before
using receipt time to choose between versions of that date. A fixture
reproduced the earlier selection of an ineligible December 4 file.
With the fix, a later delivery of a December 2 workbook and an
unavailable correction could not displace the eligible December 3
workbook. The read-only cutoff audit uses the same rule when no
verified IEX receipt supplies the exact issuer attempt.
[Cohort selector](../../scripts/observe_xlf_equity_quotes.py) · [Source tests](../../tests/test_xlf_basket_sources.py)

EDGAR separately identifies the money market fund as series
`S000010701` and Class G as `C000146109` (`SSOXX`). Form N-MFP Item B.6
reports a market-based end-of-day NAV for each covered business day.
The filing identifier establishes the public share class. The monthly
filing provides neither a crosswalk to the workbook's identifier nor a
December 3 transaction NAV for the basket cutoff.
[EDGAR Class G identifiers](https://www.sec.gov/Archives/edgar/data/1107414/000141036826091017/0001410368-26-091017-index.html) · [Form N-MFP](https://www.sec.gov/files/formn-mfp.pdf#page=6)

The archived SEC submissions response received at 11:50:03.552 UTC
listed ten October reports and zero November reports among the
registrant's recent N-MFP filings. The rule calls for filing by the
fifth business day of the next month. The follow-up check is loaded for
December 8 at 9:00 a.m. Eastern. These observations measure filing-list
availability. The December 3 valuation requirement remains open.
[SEC submissions endpoint](https://data.sec.gov/submissions/CIK0001107414.json) · [Monthly reporting rule](https://www.ecfr.gov/current/title-17/chapter-II/part-270/section-270.30b1-7)

The issuer report SHA-256 is
`e649e00301d65f56bf26a2d074270bcb543166c18f1955c1f5206d58f698aef6`.
The replayed EDGAR report SHA-256 is
`7bbfd4524ba73e227c0a8e214cad9174508160c0e45af5777d6e46b845f3eada`.

```sh
uv run --no-sync python scripts/audit_xlf_money_market_filings.py verify \
  --attempt 20261204T115003161818Z
```

## December futures receipt verification

CME's October 23 sector report identifies one December Financial
Select Sector contract as `XAFZ6` on Globex and `IXAZ6` in Bloomberg
symbology. The report summarizes October 19–23. CME's public quote
service has a minimum ten-minute delay. Direct requests from the
observer host to the product, fixing, sector report and quote-timing
pages all timed out at 11:56 UTC on December 4. The indexed CME report
provides the symbol crosswalk. No decision-time bid or offer was
observed.
[CME sector report](https://www.cmegroup.com/reports/cme-equity-sector-products-report.pdf#page=1) · [CME public quote timing](https://www.cmegroup.com/trading/about-quotes.html)

The read-only verifier accepts a local recorder's JSON receipt for
one `GLBX.MDP3` MBP-1 observation. The envelope identifies version
`1`, mode `live`, the dataset, and schema `mbp-1`. Its `mapping`
contains the same subscription's Databento input and output symbol
types and symbols, `instrument_id`, `start_ts`, `end_ts` and local
mapping receipt time. Its `book` contains `rtype`, `publisher_id`,
`instrument_id`, `ts_event`, `ts_recv`, `flags`, the level-zero prices
and sizes, and local book receipt time. The book fields use the
Databento CSV column names and integer encodings. Both local receipt
fields are `local_received_ns`. The envelope's `available_at_ns`
records when the combined evidence became usable locally. All clocks
use integer UTC epoch nanoseconds. The report identifies the input
bytes by SHA-256 and keeps the Eastern session date separately.
[Databento symbol mappings](https://databento.com/docs/conventions/symbology#symbolmappingmsg) · [MBP-1 fields](https://databento.com/docs/schemas/mbp-1) · [Book flags](https://databento.com/docs/conventions/common-fields-enums-types#flags)

The fixture accepted a two-sided book at the five-second comparison
limit. A receipt available one nanosecond after the cutoff and a
quote one nanosecond past the age limit each failed. The verifier also
rejected the next contract, a continuous input, an expired mapping,
a missing local timestamp, a flagged book, a crossed market, and a
zero size. The CLI stays pending until the scheduled cutoff. The
five-second window is an explicit reproduction parameter for this
comparison. A future experiment still needs to declare its window.
[Verifier](../../src/tradingbuddy/research/futures_quote_receipt.py) · [Receipt tests](../../tests/test_futures_quote_receipt.py)

The standalone audit reads `capture.json` under
`data/quarantine/xlf-futures-receipt-v1/<Eastern session date>/` in
the private archive. With a receipt in that location, replay the
December 4 check using the documented contract and age limit.

```sh
uv run --no-sync python scripts/audit_xlf_futures_receipt.py \
  --session 2026-12-04 --contract XAFZ6 --max-quote-age-ms 5000
```

The fixture establishes the verifier's behavior. An entitled capture
still needs to establish the mapping and book on the same subscription,
record the local clocks, and retain the stream evidence for how the
book was selected. The combined basket audit still records the futures
quote as unobserved.

The deployment's market data configuration has Alpaca credentials.
Alpaca documents equities, options, and crypto through its market data
SDK. Databento's `XAF` catalog entry confirms the product and MBP-1
schema under `GLBX.MDP3`. No Databento credential is configured in the
checkout or the private observer runtime.
[Alpaca market data SDK](https://alpaca.markets/sdks/python/market_data.html) · [Databento XAF catalog](https://databento.com/catalog/cme/GLBX.MDP3/futures/XAF)

Databento's public 513-byte MBP-1 test vector decoded with
`databento-dbn` 0.76.0. The metadata reported `GLBX.MDP3`. Both
records had type `1`, publisher `1`, flag `128`, an ordered pair of
vendor clocks, and a two-sided book. The records carried no local
clock. This checks the decoder and field layout independently of the
local fixture. The input SHA-256 is
`b6ea8469368c6e3c1e857ea6e7efebac7be5079473ca7176c870eb888ba4e9e0`.
[Databento DBN test vector](https://github.com/databento/dbn/blob/main/tests/data/test_data.mbp-1.dbn)

## Exact futures stream capture and replay

The read-only recorder opens one raw-symbol `GLBX.MDP3` MBP-1
subscription. It requests no gateway replay or snapshot and disables
automatic reconnect. It retains the SDK's binary DBN record for each
callback alongside the host's receipt and availability clocks. The
private attempt also records the actual gateway dataset, the connection
check at the cutoff, and the request and close times. Its checksum
covers both the records and the capture metadata.
[Recorder](../../scripts/observe_xlf_futures_quote.py) · [Databento live subscriptions](https://databento.com/docs/api-live/client?lang=python)

Replay checks the checksum and decodes each complete record available
at the cutoff. It binds the latest visible book to the visible raw
symbol mapping and checks that the exact contract and exchange
publisher agree. A gateway error, slow-reader warning, missing
dataset metadata, or unrecovered book gap blocks the result. A
newer invalid update also blocks the result, so an earlier usable
book cannot mask it. The cutoff uses application availability at
the callback. The capture file is written after the session closes.
[Replay](../../scripts/audit_xlf_futures_receipt.py) · [Databento slow-reader behavior](https://databento.com/docs/api-live/basics#slow-reader-behavior)

The recorder takes a session, contract and scheduling lead as
arguments. With an entitled key in its environment, an example
invocation for the December 4 collection is shown below. The lead
only schedules connection setup. The verifier takes its quote age
limit separately.

```sh
uv run --with databento==0.92.0 python scripts/observe_xlf_futures_quote.py \
  --session 2026-12-04 --contract XAFZ6 --lead-seconds 15
```

The command prints its attempt name. Pass that exact name to
`audit_xlf_futures_receipt.py --stream-attempt` with
`uv run --with databento-dbn==0.76.0`. The file is stored under the
session's `stream/` directory in the same private archive. The CLI
replayed a two-record synthetic DBN stream built with the official
SDK. That replay preserved the mapping and measured the fixture's
900 ns quote age. The configured runtime still lacks CME stream
credentials, so the decision-time futures observation remains open.

### Futures evidence in the combined audit

The combined audit can now verify an explicitly selected futures
stream attempt at the same 10:00 a.m. Eastern cutoff as the equity
and FX receipts. It waits until the recorded close of the stream
before validating the archive, then checks the local availability of
the mapping and book at the market cutoff. It preserves the
matching-engine, vendor capture-server and local clocks. The audit
retains the explicitly supplied contract and maximum quote age.
[Databento MBP-1 field definitions](https://databento.com/docs/schemas/mbp-1#fields-mbp-1) · [Combined audit](../../scripts/audit_xlf_cutoff_inputs.py)

An end-to-end synthetic CLI run decoded the exact-contract mapping
and book using Databento's DBN decoder. It marked the futures quote
observed and kept the basket blocked on the other absent inputs.
The tests also checked that a corrupt stream was withheld at an
earlier audit time, then rejected once visible, and that a quote
could fail the supplied age limit.

The December 4 replay of the actual private basket archive still
shows incomplete equity coverage and unobserved futures quote,
futures position, money-market NAV, and cash and margin. That
replay's SHA-256 is
`609376ac84a820113bbfb008785885a243ef99a4928e2a854b6fa9abedc5d86c`.

For a retained live attempt, the combined audit accepts the UTC
attempt name, exact contract, and quote age in milliseconds.

```sh
uv run --with databento-dbn==0.76.0 python scripts/audit_xlf_cutoff_inputs.py \
  --session 2026-12-04 --futures-stream "$xlf_futures_attempt" XAFZ6 5000
```
