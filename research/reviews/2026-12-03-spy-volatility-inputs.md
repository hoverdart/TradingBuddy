# Monthly SPY volatility-sizing input audit

December 3, 2026. Exploratory data coverage, before registration.

## Research question

Would varying SPY exposure using only the preceding month's observations add
value over a fixed SPY/cash mix with the same intended SPY exposure on a
development sample? Moreira and Muir use the inverse of the preceding month's
realized variance to scale their factor portfolios. Their baseline scaling
constant uses the full sample, and the paper separately examines a cap of one
on the multiplier. The TradingBuddy proposal would apply a cap of 100% to a
single SPY/cash account, with no borrowing or shorting. The cap makes the
scaling constant part of the rule because it determines when the cap binds.
[Moreira and Muir, sections I.B and II.B](https://amoreira2.github.io/alan-moreira.github.io/VolPortfolios_published.pdf)

Cederburg and coauthors distinguish weights fit after the fact from those
available to an investor at decision time and document instability in their
portfolio-combination regressions. For this proposal, determine the scaling
constant and the control's fixed exposure using development data, then lock
both before any later evaluation. Treat both accounts identically for cash
accrual, funding, settlement, and transaction costs. Measure realized
allocation separately from intended allocation if positions need rounding or
orders remain unfilled. The development interval, close definition, variance
estimator, zero-variance rule, execution policy, and account cash terms remain
unresolved. [Cederburg et al., sections 2, 4 and 5](https://www.lehigh.edu/~xuy219/research/COWY.pdf)

### A high-volatility-only candidate

Bongaerts, Kang, and van Dijk estimate next-month volatility from the
previous month, classify the estimate against the history available at that
point, and resize only in the extreme states. Their conventional rule
uses inverse volatility, while Moreira and Muir use inverse variance.
The conditional paper uses historical quintiles, requires ten years of
daily observations for its long-run target, and omits the final trading
day when estimating the previous month's volatility so the estimate is
available ahead of its rebalance.
[Bongaerts, Kang, and van Dijk, equations 2–3 and portfolio construction](https://repub.eur.nl/pub/130215/Bongaerts-Kang-van-Dijk-Conditional-volatility-targeting-2020-FAJ.pdf#page=5)

Under a 100% SPY ceiling with a fully invested normal allocation, the
paper's low-volatility increase has no room to operate. A feasible
candidate asks whether decreasing exposure only during high-volatility
months adds value over a constant SPY/cash mix with the same intended
development exposure. The comparison would use the same monthly calendar,
position rounding, execution inputs, and cash rules. The high-state
boundary, development period, volatility target, and eligibility rule for
the final formation close remain open. The candidate is separate from the
inverse-variance proposal above.

The retained CTA directory's earliest summary CSV is January 2, 2014.
Its 1,258 dated files through December 31, 2018 cover every scheduled
session in that interval by filename. This gives five calendar years of
listed summary files before the 2019 coverage grid, short of the published
rule's ten-year target history. The NYSE Arca Closing Prices specification
lists entitled history from December 1, 2008, but defines its `Last Price`
as a final trade field and allows a carried price on no-trade days. Coverage
and official-close equivalence for the earlier period remain unverified.
[CTA file inventory](https://ftp.nyse.com/cts_summary_files/) · [NYSE Arca Closing Prices fields and entitled history](https://www.nyse.com/publicdocs/nyse/data/TAQ_Closing_Prices_Client_Spec_v1.2.pdf#page=3)

### State Street's historical workbook covers NAV

The workbook linked from the official SPY fund page has one `navhist`
sheet. Its four data columns are date, NAV, shares outstanding and total
net assets. It has 5,792 dated rows spanning December 1, 2003 to December
3, 2026. From 2009 through 2018 it includes all 2,516 scheduled exchange
sessions and three additional rows on days without exchange trading.
Those dates were October 29 and 30, 2012 during Hurricane Sandy and
April 18, 2014 on Good Friday.
[State Street SPY fund page](https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy) · [NYSE Arca filing on the Sandy closures](https://www.sec.gov/files/rules/sro/nysearca/2013/34-70097.pdf#page=6) · [NYSE Arca Good Friday circular](https://www.nyse.com/publicdocs/nyse/markets/arca-options/rule-interpretations/2014/NYSEArca%20RBO-14-05%20Good%20Friday%20EED%20Processing.pdf#page=1)

On the already examined 251 dates, NAV rounded to the nearest cent
differed from the corroborated Arca close on 241 dates. On July 1, 2019,
the workbook reports NAV of $295.55 after rounding and the CTA Arca
close was $295.66. The workbook supplies a separate valuation source. It
leaves the pre-2014 exchange-close history and original NAV publication
times unresolved. A candidate using NAV to measure volatility would
need its own source-availability rule and distribution treatment before
registration. [Completed CTA grid](#completed-cta-grid)

The quarantined workbook was retrieved on December 5, 2026 at
`06:36:10.342808Z`. Its SHA-256 is
`f8ad61e4defc0a8ad9490d78a9de1c8eb394818e47dd2849cffe35013b6bec38`.
The `spy-issuer-nav-workbook-v1/coverage.json` receipt contains the workbook
hash, the calendar reconciliation and the bound CTA overlap check. Its
SHA-256 is `b35d4d6a3196b494d36d7bcbabe2996a3948f3a1e22989a9fc19fdd8dd5dce77`.

### Other sources for earlier exchange closes

Cboe's Equity EOD Summary lists coverage from January 2010. Its
supplementary file uses a primary-exchange closing flag and a specific
trade condition to identify the official close. The public sample has
no SPY row. Its summary contains February 19, 2020 records inside a
file named for June 1, 2016 and has three same-priced primary-close
prints for one symbol at different times. A coverage check would have
to validate record dates and handle repeated marks. The product's
listed start date leaves 2009 outside its scope.
[Cboe product and sample](https://datashop.cboe.com/equity-eod-summary) · [Cboe file specification](https://datashop.cboe.com/documents/Equity_EOD_Summary_Layout.pdf#page=2)

The NYSE Daily TAQ client specification describes licensed Trades
files derived from the SIPs and dates the Trades history to April 24,
2002. That range includes the full missing 2009–2013 interval. The
specification distinguishes the market-center closing trade from the
official-close message. Entitlement and actual early SPY records
remain unverified. [Daily TAQ client specification](https://www.nyse.com/publicdocs/nyse/data/Daily_TAQ_Client_Spec_v3.0b.pdf#page=5)

The archived Cboe sample SHA-256 is
`23ff4e0bdc0394b3c46c19360a1e954faa46c6beea79853009d691f61c153fed`.

### WRDS access and the historical tape format

UC Berkeley lists NYSE TAQ under its WRDS subscriptions. The WRDS
catalog lists separate millisecond datasets for 2009 through 2013. The
2009 and 2013 dictionaries and Berkeley's TAQ query link redirected to
sign-in. Account entitlement, permitted use for this project, and the
underlying SPY rows remain unverified. Berkeley's library also calls
for checking license terms before using licensed data with AI tools.
[Berkeley subscription list](https://guides.lib.berkeley.edu/c.php?g=1395730&p=10323507) · [WRDS TAQ catalog](https://wrds-www.wharton.upenn.edu/pages/about/data-vendors/nyse-trade-and-quote-taq/) · [Berkeley data-use guidance](https://guides.lib.berkeley.edu/mids-capstone)

The dated NYSE specifications identify Arca as `P` and the CTS closing
trade as condition `6` in the legacy layouts. The 2013 specification
also gives the official-close message its own condition, `M`. An
extraction should retain the dated primary listing, source, raw sale
conditions, message sequence, correction indicator and timestamp at
its supplied precision. It should report the auction trade and any
official-close message separately and retain conflicts as unresolved.
Preserve the New York session date alongside UTC timestamps. Compare
an entitled overlap against the audited CTA and auction records before
adopting that source for formation. No early session was verified in
this catalog check.
[NYSE early layout](https://www.nyse.com/publicdocs/nyse/data/Daily_TAQ_Client_Spec_2Oct2006to31Jul2012.pdf#page=17) · [NYSE August 2012 layout](https://beta.nyse.com/publicdocs/nyse/data/Daily_TAQ_Client_Spec_1Aug2012to2Feb2013.pdf#page=21) · [NYSE 2013 layout](https://www.nyse.com/publicdocs/nyse/data/Daily_TAQ_Client_Spec_03Feb2013to30Nov2013.pdf#page=24)

### A separate VIX-based risk candidate

A separate monthly rule could reduce SPY exposure when the preceding
session's VIX close is above a threshold fixed in development. It would
use the same fixed-exposure control and funding, settlement and quote
rules as the realized-volatility proposal. VIX uses SPX options to
measure 30-day implied volatility. It also reflects the price of
variance risk, so its signal has a different interpretation from the
preceding month's observed SPY price variation. The threshold, reduced
weight, development window and prospective registration remain open.
[Cboe methodology](https://cdn.cboe.com/resources/vix/VIX_Methodology.pdf#page=1) · [Bekaert and Hoerova](https://www.ecb.europa.eu/pub/pdf/scpwps/ecbwp1675.pdf#page=1)

| Input check | Coverage |
| --- | ---: |
| Cboe VIX daily closes on scheduled NYSE sessions, 2009–2018 | 2,516 of 2,516 |
| Same sessions present in the January 1, 2019 ALFRED vintage | 2,516 of 2,516 |
| January 1, 2019 vintage agrees with current Cboe closes, 2009–2018 | 2,515 of 2,516 |
| Exact preceding-session close present in the prior-calendar-date ALFRED vintage | 12 of 12 |
| Prior vintage's close agrees with the current Cboe archive | 12 of 12 |
| Decision-date vintage includes the eventual close for the decision session | 12 of 12 |

The audit uses the existing twelve 9:32 a.m. Eastern cutoffs. Each
prior-calendar-date vintage records the required close at day resolution.
The decision-date vintage kept the same value for the preceding session
and also included an observation for the decision session itself. That
session's close falls after the opening cutoff. The historical Cboe
download and ALFRED vintages leave exact publisher delivery and original
local receipt times unverified. ALFRED republishes the Cboe series.
[Cboe daily history](https://www.cboe.com/tradable_products/vix/vix_historical_data) · [ALFRED VIX vintages](https://alfred.stlouisfed.org/series?seid=VIXCLS)

The one historical discrepancy was November 27, 2009. The January 1,
2019 vintage reports 24.74, as do the November 22, 2010 and April 17,
2014 vintages. The December 4, 2026 vintage and the current Cboe file
both show 24.85. An as-of-January-2019 reconstruction would preserve the
earlier value. The three follow-up receipts are retained alongside the
main audit. [ALFRED series](https://alfred.stlouisfed.org/series?seid=VIXCLS)

```sh
uv run --no-sync python scripts/audit_spy_vix_inputs.py
shasum -a 256 data/quarantine/spy-vix-input-coverage-v1/coverage.json
```

The report binds 26 archived responses and reproduces byte for byte.
Its SHA-256 is `74e69fd6f0cb0478093a72d3eaada017fe9c9ac9989ddf706ba4b9ba0d831fb9`.

#### Daily coverage and the dated vintage revision

The calendar check extends through all 252 SPY openings in 2019. The
current Cboe archive contains the required prior session on all 252
dates. The ALFRED prior-calendar-day vintage contains it on **249 of
252** openings, and all 249 values agree with Cboe. The original twelve
monthly checks reconcile against their separately archived single
vintages, including the individual values inside each request window.
The date-of-opening vintage contains the required close in each of the
three exceptions. Its calendar date leaves availability by 9:32 a.m.
Eastern unresolved. Across the full calendar, 249 date-of-opening
vintages also contain that day's eventual close, which is outside the
morning cutoff.
[ALFRED vintage downloads](https://alfred.stlouisfed.org/series/downloaddata?seid=VIXCLS) · [Daily VIX audit](../../scripts/audit_spy_daily_vix_inputs.py)

| Opening | Required VIX close | Last vintage missing the close | Next vintage containing it |
| --- | --- | --- | --- |
| April 22, 2019 | April 18 | April 21 | April 22 |
| April 23, 2019 | April 22 | April 22 | April 23 |
| October 14, 2019 | October 11 | October 13 | October 14 |

Six individual ALFRED requests reproduced the three gaps. Each close
that appears in the opening-date vintage agrees with the current Cboe
archive. The shorter April 21 request returned out-of-range history,
which the verifier rejected. The confirmation uses the existing
14-calendar-day request window.

The November 27, 2009 discrepancy changes from 24.74 in ALFRED's
June 2, 2021 vintage to 24.85 in its June 3 vintage. Annual samples
bracketed the change in 2021, and monthly samples narrowed it to
June 1 through July 1. Every calendar date in that window was checked.
The June 3 value agrees with current Cboe history. The original
publisher correction time and reason remain unknown.
[Federal Reserve real-time period documentation](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html) · [Revision audit](../../scripts/audit_spy_vix_revision.py)

```sh
uv run --no-sync python scripts/audit_spy_daily_vix_inputs.py
uv run --no-sync python scripts/audit_spy_daily_vix_inputs.py --confirm-gaps
uv run --no-sync python scripts/audit_spy_vix_revision.py
```

The private daily coverage report has SHA-256
`d8bef3a270bab3a5462a43bbb816c3e423415176c56bbe99202a3f14ad7bc6b8`.
The private gap-confirmation report has SHA-256
`8cf9ba43924ee2648cffa394e5df9bba6a14cf18669fcd345542da59f7201d59`.
The private revision report has SHA-256
`cefbeec7b7b8a5fd780d79ebf49e55380479bdd2d4d1c4429e39da95b1458e7e`.

#### Contemporary quotes and the exchange dissemination clock

Market reports dated April 18, April 22 and October 11 quote 12.09,
12.42 and 15.58 respectively, matching today's Cboe archive. All
three reports carry their publisher's closing-session date, earlier
than the corresponding SPY opening. That supports contemporaneous
public reporting, with no original article versions or local receipt
times available in the archive. Eastspring and CaixaBank independently
show 12.42 in reports dated April 23. Their PDF creation fields read
02:04:45 and 07:02:23 UTC that day. Those fields describe document
creation and leave release time unverified.
[April 18 market report](https://www.investing.com/news/stock-market-news/us-stocks-higher-at-close-of-trade-dow-jones-industrial-average-up-042-1840455) · [April 22 market report](https://www.investing.com/news/stock-market-news/us-stocks-mixed-at-close-of-trade-dow-jones-industrial-average-down-018-1842125) · [October 11 market report](https://www.investing.com/news/stock-market-news/us-stocks-higher-at-close-of-trade-dow-jones-industrial-average-up-121-1995373) · [Eastspring bulletin](https://www.eastspring.com/docs/librariesprovider6/our-perspectives/daily-bulletin/daily-bulletin_190423.pdf) · [CaixaBank bulletin](https://www.caixabankresearch.com/sites/default/files/content/file/2019/04/20190423_cmorning_cxbk.pdf)

Cboe lists historical Main Channel ticks for active indices beginning
in 2004. The tick specification gives a dissemination timestamp, with
millisecond precision from January 14, 2019. The companion daily file
has a date and close price. The listed daily-file delivery window opens
after 9:30 a.m. Eastern on the next trading day, so the schedule leaves
delivery by 9:32 unverified. The products describe different clocks.
[Tick archive](https://datashop.cboe.com/main-channel-tick-data) · [Tick specification](https://datashop.cboe.com/documents/Main_Channel_Tick_Data_v1.pdf) · [Daily summary](https://datashop.cboe.com/main-channel-end-of-day-summary)

The public samples both cover September 3, 2024. The 59 VIX ticks use
an explicit `-05:00` offset even though the file specification describes
UTC. Their normalized UTC span is `07:15:01.261` to `07:29:31.321`.
The sample ends before the close and its final tick differs from the
summary close. The summary close matches the public history. The
2019 tick files remain uninspected. The research audit leaves all
three missing prior-day ALFRED vintages unresolved for replay.
[Public sample audit](../../scripts/audit_cboe_vix_tick_source.py)

```sh
uv run --no-sync python scripts/audit_cboe_vix_tick_source.py
```

The private sample report has SHA-256
`498088cfe9ad56c1d313b1e6abb0ac72aaa8c9f2c60be0ae99468121d64d0daf`.

#### Prospective VIX close receipts

The observer archives the public Cboe CSV and its request and receipt
times. The audit requires the exact preceding New York exchange session
and records the latest successful response available by 9:32 a.m.
Eastern. It uses 4:15 p.m. Eastern as the earliest eligible request on
the preceding session, including on shortened days. That is the end
of the regular dissemination window in Cboe's methodology. It is a
conservative check on request timing. The receipt time establishes
when this observer could use the response.
[Cboe calculation and dissemination hours](https://cdn.cboe.com/resources/indices/governance/Volatility_Index_Methodology_Cboe_Volatility_Index.pdf#page=8)

An unchanged response preserves the first locally observed version.
A verified later response that omits the exact close withdraws it while
the cutoff is still open. Receipts after the cutoff stay outside the
opening snapshot. The audit also retains the latest eligible response
hash so an absent close can be traced to its source or to a missing
successful request.
[Receipt-boundary tests](../../tests/test_observe_spy_vix.py)

The first manual receipt at `2026-12-05T07:00:48.803899Z` contained the
December 4 close required for the December 7 opening. The local
LaunchAgent trial repeated the same response body at
`2026-12-05T07:03:46.549406Z`. It exited successfully and the timestamped
audit kept the first receipt as the selected version. A replay one
microsecond earlier had no selected value. The December 4 opening
cutoff had already passed by both receipts and stayed unobserved.
The December 7 cutoff remains pending.

The private LaunchAgent `org.tradingbuddy.spy-vix-observer-202612` is
loaded for 9:27 a.m. Eastern on December 7, January 4 and February 1.
It also attempts a 7 p.m. Eastern capture on December 31 and January 29
for the two monthly formation cutoffs. The archive is separate from the
historical vintages. The capture schedule is a coverage diagnostic.
Actual future captures and publisher release times remain open.

```sh
uv run --no-sync python scripts/observe_spy_vix.py audit
uv run --no-sync python scripts/observe_spy_vix.py audit --as-of 2026-12-05T07:03:46.549406Z
```

The private `spy-vix-observation-audits-v1/2026-12-05-initial-receipts.json`
report has SHA-256 `c048ae29ab026b8bc8b660fd9afb3ecb4d1c91c2fa18fbb2472035581f2de2ce`.

#### Common opening evidence for the VIX candidate

The joined audit checks the exact previous-session VIX close, the
available EFFR benchmark observation, and a two-sided SPY quote on the
IEX stream at each existing 9:32 a.m. Eastern cutoff. The quote must
have arrived by the cutoff and be at most two seconds old at the
cutoff, using the existing freshness diagnostic. An archive with bars
and status messages alone cannot verify a quote. The quote clock is
the subscriber's recorded receipt time. Durable availability to a
downstream decision process remains unverified. The report retains
the issuer close context and the December distribution snapshots at
their declared ex-date cutoffs. A listed payment date establishes
issuer terms. Actual account credits and fills remain unverified.
[Alpaca IEX stream documentation](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data) · [Distribution cutoff evidence](2026-12-03-spy-issuer-availability.md#december-distribution-receipts-at-the-ex-date-cutoffs)

| Opening date | Prior VIX close | EFFR observation | IEX quote evidence |
| --- | --- | --- | --- |
| December 4 | No receipt by cutoff | Observed | Archived stream had no quote subscription |
| December 7 | Already observed | An observation was available | Opening capture pending |

The December 7–10 checks use the existing shared 30-minute stream. A
separate two-minute private LaunchAgent is loaded for January 4 and
February 1 at 9:29 a.m. Eastern. A read-only preflight confirmed IEX
subscriptions for quotes, bars and status messages for SPY and XLF.
The monthly job has zero scheduled runs so far. The audit labels dates
outside these capture windows as unscheduled.

```sh
uv run --no-sync python scripts/check_spy_vix_candidate_inputs.py \
  --as-of 2026-12-05T07:09:15.061349Z
```

The 39-opening coverage report reproduced byte for byte. The private
`spy-vix-candidate-input-audits-v1/2026-12-05-initial.json` receipt has
SHA-256 `be31a4cb662f4e342223395b30795b3f6be24bb0fdcf7cb8b9f70d1a796ea5cb`.

#### Local quote writes at the monthly cutoff

The January 4 and February 1 observer now records the completion time
of each quote frame's local `fsync` and the byte count through that
frame. The verifier checks each receipt against the raw quote tape and
rebuilds the 9:32 a.m. Eastern book from the prefix committed by that
instant. The joined audit reports the SPY book and its freshness under
`durable_cutoff` alongside the subscriber's receipt-time book. A quote
committed at the cutoff qualifies. A quote committed a microsecond
later is outside the committed prefix, even when the subscriber had
already received it. The fixture also confirms that a mismatched byte
boundary invalidates the write evidence.

The scheduled monthly agent was loaded with the new option, and its
collector confirmed the real IEX subscriptions in a read-only preflight.
Both scheduled sessions are pending. The December shared capture still
supports subscriber receipt times only. The new evidence measures when
the local write completed.
[Quote capture](../../scripts/probe_alpaca_stream.py) · [Cutoff verification](../../scripts/verify_alpaca_stream.py)

#### Independent quote reads at the monthly cutoff

A second process is scheduled at 9:31 a.m. Eastern on January 4 and
February 1. It reads the growing local tape and records a checksum
through the last complete frame it read by 9:32. The collector records
that receipt's checksum in its closing manifest. The verifier projects
the `reader_cutoff` book from frames that were both read by that process
and committed by the collector before or at the cutoff. The audit
continues to report the subscriber receipt and local write views, so an
absent reader receipt cannot count as evidence of a read.

A separate-process fixture found both complete lines and excluded the
one completed after the cutoff. A second fixture confirms that a frame
read by the independent process can still be excluded when its write
completed late. These fixtures test file and clock behavior. Both
scheduled sessions and any consumption by a strategy remain unverified.
[Independent quote reader](../../scripts/observe_opening_quote_reader.py) · [Cutoff verification](../../scripts/verify_alpaca_stream.py)

## Historical coverage

The calendar grid reuses the twelve first trading sessions of 2019 from the
sector feasibility audit. At each date it checks the preceding completed New
York calendar month and the session immediately before that month. Each window
contains 19 to 23 scheduled formation sessions plus its baseline close. The
execution input check starts two minutes after the scheduled open, at 9:32 a.m.
Eastern for all twelve dates. The five-second quote window includes the start
and excludes the end. These are previously examined calendar dates selected for
coverage. [2019 calendar grid](2026-12-03-sector-monthly-coverage.md)

| Input | Coverage | Observed evidence |
|---|---|---|
| Alpaca SIP daily closes | November 30, 2018 to November 29, 2019 | All 251 scheduled closes in each of the raw and split-only requests. Their close values were identical. |
| Formation windows | December 2018 through November 2019 | All 12 had every required close, including each preceding session. |
| Cash distributions | November 30, 2018 to December 31, 2019 ex-dates | All five matched the issuer's date and exact amount, including four inside the formation span. State Street supplied all five payable dates. Alpaca's records omitted them. No unit actions were returned. |
| Alpaca SIP execution inputs | January 2 to December 2, 2019 | All 12 exact 9:32 a.m. minute bars and all 12 usable first quotes in the five-second window. |

Only SIP was used for the market prices and quotes. State Street was used for
distribution reconciliation. The December 2019 ex-date was outside the final
formation window, with a January 31, 2020 payable date. This distinction matters
when an account earns a distribution before it receives spendable cash.
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars) · [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1) · [State Street SPY fund and distributions](https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy)

The daily bar timestamps are session labels. The audit establishes coverage of
Alpaca vendor closes. The exchange and CTA comparisons below establish a
separate record of the Arca auction prices. The original issuer and Alpaca
distribution snapshots carry no contemporaneous publication clock.
Historical quotes expose event times. The original local receipt times are
unknown, and a quote after the mark becomes eligible only after its own
availability time. The minute bar and quote attest to coverage of different
inputs. Any eventual fill model needs its own policy and evidence, including
costs and available size. [Alpaca bar aggregation](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated) · [Related primary-close provenance audit](2026-12-03-sector-close-auctions.md)

### Historical ASX distribution releases

The Australian Securities Exchange lists a release minute for each of the
five State Street distribution notices on the fixed SPY date grid. Each notice
agrees with the archived U.S. issuer history on the exact USD amount, ex-date,
and U.S. payable date. The five amounts also match the frozen Alpaca action
records. Four notices came directly from State Street. The September notice is
a copy of the issuer PDF indexed by its ASX announcement ID in the Aspect
Huntley archive.
[ASX historical announcements](https://www.asx.com.au/markets/trade-our-cash-market/historical-announcements) · [State Street June notice](https://www.ssga.com/library-content/announcements/etfs/au/distribution-announcement-au-en_gb-spy-20190621.pdf) · [September issuer notice copy](https://www.aspecthuntley.com.au/asxdata/20190920/pdf/02149081.pdf)

| U.S. ex-date | ASX notice ID | ASX release minute (UTC) | USD per share | U.S. payable date |
|---|---|---|---:|---|
| 2018-12-21 | 02062394 | 2018-12-20 22:42 | 1.435429 | 2019-01-31 |
| 2019-03-15 | 02086719 | 2019-03-14 22:18 | 1.233119 | 2019-04-30 |
| 2019-06-21 | 02116122 | 2019-06-20 23:08 | 1.431640 | 2019-07-31 |
| 2019-09-20 | 02149081 | 2019-09-19 23:24 | 1.383619 | 2019-10-31 |
| 2019-12-20 | 02187730 | 2019-12-19 22:20 | 1.569992 | 2020-01-31 |

The audit interprets the displayed clocks as Sydney time using the local
clock convention of the ASX Market Announcements Office. It uses the end of
the displayed minute as a conservative publication bound. All five notices
were public by the previous New York evening, at least 14 hours and 5 minutes
before their scheduled U.S. ex-date opens. The first U.S. publication time,
original local receipt times, and actual account credit times remain unknown.
[ASX Market Announcements Office](https://www.asx.com.au/about/contact-asx)

## Historical exchange close evidence

The January 2019 prospectus names NYSE Arca as SPY's primary U.S. listing
exchange. The SIP distinguishes the closing trade (`6`) from the
exchange's official closing price (`M`). The audit keeps those fields
separate and queries the same 251 scheduled sessions used for the
daily-bar audit. The first-minute check is relative to each scheduled
close, including early closes.
[SPY 2019 prospectus](https://www.sec.gov/Archives/edgar/data/884394/000119312519012847/d678760d497.htm) · [NYSE Arca SIP condition filing](https://public-inspection.federalregister.gov/2016-32036.pdf?1483623938=#page=3) · [Alpaca historical auctions](https://docs.alpaca.markets/us/reference/stockauctions-1)

The auction response had one qualifying Arca `6` record in every session.
Its price matched the raw daily bar on **22 of 251** sessions. The
other 229 differed. There were **zero** Arca `M` records in the first
minute after the scheduled close. The sole `M` record in the auction
archive had an event timestamp of `00:08:12.113789Z` on August 13, for
the August 12 session. Its price differed from the daily bar. A NYSE
filing identifies August 12 as the date of a CTA SIP processing issue.
[NYSE filing on the August 12 SIP issue](https://www.sec.gov/rules/sro/nyse/2019/34-86930.pdf#page=2)

The separately paginated SIP trade requests covered all twelve predefined
month-end first minutes and returned 32,123 trades. Each window contained
two Arca `6` records, both at the price in the corresponding auction
archive. None contained an Arca `M`. An additional request for the
minute containing the late August 12 `M` event returned two Arca `6`
records and no `M`. The two historical endpoints both use SIP. Their
comparison leaves original delivery times unverified. The CTA summary
comparison below checks the auction prices against an additional
archive. The proposed strategy's close definition remains open.
[Historical coverage audit](../../scripts/audit_spy_official_close_coverage.py)

```sh
uv run --no-sync python scripts/audit_spy_official_close_coverage.py
shasum -a 256 data/quarantine/spy-official-close-coverage-v1/coverage-v2.json
```

The private report has SHA-256
`80bddd4b1f128040527073dce8a6f25bcdbee50a07e437c66270ece3576c8e95`.

### Public NYSE EOD report samples

NYSE's public EOD ETF report sample directory contains two dates
inside this formation window, October 7 and 8, 2019. The downloaded text
and XML agreed on both close fields and identified SPY as a USD listing
on NYSE Arca. On each date the exchange report's primary and consolidated
close fields agreed with each other and with the Arca `6` record in the
SIP auction archive. The raw SIP daily bars differed on both dates.
[NYSE public sample directory](https://ftp.nyse.com/Reference%20Data%20Samples/NYSE%20ARCA%20EOD%20ETF%20REPORT/) · [NYSE EOD report field definitions](https://www.nyse.com/publicdocs/nyse/data/NYSE_Arca_EOD_ETF_Report_Product_Spec.pdf#page=6)

On October 8, the raw SIP daily close equaled a separate `6` record from
venue `T`. On October 7 no closing trade in the auction response matched
the raw daily close. These are price comparisons. The daily bar's
selection rule and the original availability of the exchange reports
remain unverified. All four archived sample responses had a June 2020
HTTP `Last-Modified` date. The exchange samples cover two of the 251
sessions. Access to the full historical EOD report remains unresolved.

```sh
uv run --no-sync python scripts/audit_spy_nyse_eod_samples.py
shasum -a 256 data/quarantine/spy-nyse-eod-samples-v1/coverage.json
```

The report SHA-256 is
`d0fcb14813180d41df433558e6c0d522a38deaf896268d315b439c32fad52396`.
Use `--fetch` to capture the four public files into quarantine.
[Sample reconciliation](../../scripts/audit_spy_nyse_eod_samples.py)

### CTA closing summaries and the round-lot auction rule

The public CTA directory lists a dated closing summary for all **251**
sessions in the fixed formation span. The audit downloaded the three dates
already under review. August 12 was the documented SIP incident, and
October 7 and 8 were the public NYSE ETF report samples. Each download
passed the file total check. The consolidated and Arca participant records
agreed with the Arca closing trade and differed from the Alpaca daily bar in
all nine retained summary iterations.
[CTA file inventory](https://ftp.nyse.com/cts_summary_files/) · [CTA summary documentation](https://www.ctaplan.com/files)

| Session | Retained SPY summary iterations | First summary transmission (UTC) | CTA consolidated and Arca participant last price |
| --- | ---: | --- | ---: |
| 2019-08-12 | 1 | 2019-08-13 01:05:56.521 | $288.07 |
| 2019-10-07 | 4 | 2019-10-07 20:15:06.857 | $293.08 |
| 2019-10-08 | 4 | 2019-10-08 20:15:11.827 | $288.53 |

The August summary agreed with the late Arca `M` message at
`2019-08-13T00:08:12.113789Z`. The two October summaries also agreed with
the corresponding NYSE ETF report's primary close field. The August file
retained only one iteration. Nasdaq disclosed that the SIP incident included
incorrect official closing prices and that its index process used
consolidated closing values for Tapes A and B. The CTA rows report the last
prices from the summary stream. The audit retains their transmission and
download clocks separately. Original local receipt times remain unknown.
[August CTA closing summary](https://ftp.nyse.com/cts_summary_files/CTA.Summary.EODSUM.20190812.csv) · [Nasdaq incident notice](https://www.nasdaqtrader.com/TraderNews.aspx?id=fpnews2019-24)

The contemporaneous Arca rule defines the official close as the price of a
closing auction of at least one round lot when such an auction occurs. Arca
identifies those reports with condition `6`. All 251 sessions contain a
qualifying Arca `6` record. August 12 is the only session whose Arca closing
trade timestamp falls at least one minute after the scheduled close. This
supports the auction price as a candidate for the official-close definition
under the exchange rule. The initial CTA comparison covers three sessions.
The full-grid comparison below covers the remaining dates. Original
decision-time delivery remains unverified.
[SEC approval and rule text](https://www.federalregister.gov/documents/2018/03/26/2018-06014/self-regulatory-organizations-nyse-arca-inc-order-approving-a-proposed-rule-change-to-amend-nyse) · [NYSE Arca condition reporting](https://public-inspection.federalregister.gov/2016-32036.pdf?1483623938=#page=2)

```bash
uv run --no-sync python scripts/audit_spy_cta_eod_summary.py --fetch
uv run --no-sync python scripts/audit_spy_cta_eod_summary.py
shasum -a 256 data/quarantine/spy-cta-eod-summary-v1/coverage.json
```

The private report has SHA-256
`898aaa1dfa4a64a65d20c7be19be64723d50c56d0fbfad510ecb5b91d9a6309a`.
It binds the public directory, three CTA summary files, both NYSE samples,
and the original Alpaca receipts.

#### Full-grid collection

`--full-grid` checks the same 251 formation sessions and reuses retained HTTP
receipts. Add `--fetch` to retrieve missing files. The audit reports failures
by session and writes `coverage-full.json` once every date passes. The
earlier CTA export uses separate Equity, Tape B, and participant fields. Its
Arca participant row can cross an output-clock tick after the consolidated
row. The parser checks the file order and keeps both transmission clocks
when they differ. The legacy banner continued to display `EST` after the
March 2019 daylight-saving change. On March 11 the banner read 8:48:17 p.m.,
and the file's HTTP modification time was 00:52:01 UTC on March 12. The
audit treats those legacy clock readings as New York local time.
[CTA legacy summary format](https://www.ctaplan.com/publicdocs/ctaplan/notifications/trader-update/cts%20output%20spec%20v%2076a_042215.pdf#page=51)

```bash
uv run --no-sync python scripts/audit_spy_cta_eod_summary.py --full-grid --fetch
uv run --no-sync python scripts/audit_spy_cta_eod_summary.py --full-grid
```

At the first expanded checkpoint, 66 sessions and 260 summary iterations
were verified, and 185 sessions were still awaiting collection. Both CTA
fields agreed with the Arca closing trade in all 260 iterations. The
checkpoint is `checkpoints/coverage-66.json` in the private CTA archive.
Its SHA-256 is `da08cc21692ea3f522d1976e32c27b9416dfd7b7325be373038050bbd4fea3d9`.

After checking the legacy clock across the March change, the next checkpoint
verified 87 sessions and 344 iterations. Both CTA fields still agreed with
the Arca closing trade in every verified iteration. The checkpoint is
`checkpoints/coverage-87.json` with SHA-256
`17d7886208d3c421226e6223f5fce08ef8c76e9ef439f113619002da6582c31c`.

#### Completed CTA grid

The offline audit verified all **251** files, covering **54,212,620**
archive rows and **998** SPY summary iterations. Both CTA fields agreed
with the Arca closing-auction price in every iteration. Each field
disagreed with Alpaca's raw daily close on **229** sessions, covering
911 iterations. Neither CTA field changed its SPY close price between
retained iterations on any date.

The first paired summary transmission was before the next session's
9:32 a.m. Eastern cutoff on all 251 dates. The check used the later of
the first consolidated and Arca participant transmission times. The
shortest lead was 12 hours, 26 minutes, and 3.479 seconds, following the
August 12 SIP incident. Every close needed for each of the twelve monthly
formation windows passed the same transmission-time check at its opening
cutoff. The output timestamps establish the source clock. Original local
receipt and the strategy's final price-source rule remain open.
[Formation windows and decision clocks](../../scripts/audit_spy_volatility_inputs.py)

The offline result reproduced byte for byte. The private `coverage-full.json`
report has SHA-256
`ae318fcc18fafc38f91f2ae3848bc89f87189f353852122cd0616275350e2aea`.

### SIP trade records behind the sample differences

The follow-up traced all three mismatches in the public exchange
samples, two for SPY and one for XLV. It queried historical Tape B
trades from one minute before the scheduled core close to midnight
Eastern, giving 40,471 trade records across six response pages. A
trade can set the daily close under the published condition rules
only when all its conditions permit that update. The trace examines
the last trade that can update an established close, with the strictest
condition taking precedence. [Alpaca bar aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

| Session and symbol | Arca closing trade (UTC) | Last close-updating trade (UTC) | Conditions beyond regular sale |
| --- | --- | --- | --- |
| October 7 SPY | `20:00:00.108551577` | `20:00:00.511288738` | None |
| October 8 SPY | `20:00:00.111102571` | `20:00:00.811200` | Closing trade and cross trade |
| October 7 XLV | `20:00:00.055085123` | `20:00:00.112274962` | Intermarket sweep |

In all three cases the final close-updating trade came from SIP venue
`T`, followed the NYSE Arca closing trade, and matched the raw daily
bar. The archived records had no unknown conditions. Four repeated
trade records shared the venue, identifier, price, size and conditions
of earlier records and kept their own event timestamps in the trace.
The current documented rule reproduces the three observed bar closes
from historical event order. The original delivery times and which
rule version ran in 2019 remain unknown.

```sh
uv run --no-sync python scripts/trace_sip_daily_closes.py
shasum -a 256 data/quarantine/nyse-eod-sip-close-conditions-v1/coverage.json
```

The retained report has SHA-256
`7729b179574b25bcf4eb9c6a69575d556381537d8b2d0c3af8fb99585b291388`.
[Close-condition trace](../../scripts/trace_sip_daily_closes.py)

## Source-clock evidence at the twelve historical openings

The joined audit pins the existing CTA, ASX, Alpaca SIP, and two EFFR
coverage reports. It rechecks the individual SIP minute and quote archives
and the single-day ALFRED vintages. At each fixed 9:32 a.m. Eastern opening,
it selects the latest paired CTA summary transmitted by the cutoff and
records the first paired transmission separately. All **12** formation
windows had the required **20 to 24** matched Arca closes, including the
preceding baseline session. All **four** distributions with an ex-date
inside a formation month had public terms by its cutoff. The December 2019
ex-date falls after the last formation window. Each opening had a prior-day
EFFR vintage, and the additional effective date in each same-day vintage
has only date-level publication evidence.

The SIP archive had an exact minute label at every opening. The first usable
quote in each five-second window followed the opening mark by **0.736 to
150.079 milliseconds** on the source event clock. The original requests
start at the mark. The separate quote-boundary audit below covers the
preceding five seconds. The historical source clocks leave original local
receipt and broker cash credit times unresolved.
[Joined cutoff audit](../../scripts/audit_spy_historical_cutoffs.py) · [Prior-vintage EFFR audit](2026-12-03-spy-cash-rate-coverage.md#observed-coverage)

```bash
uv run --no-sync python scripts/audit_spy_historical_cutoffs.py
shasum -a 256 data/quarantine/spy-historical-cutoffs-v1/coverage.json
```

The joined report reproduces offline. Its SHA-256 is
`1c4044d35450ec3b8b71a97eab563a56d45a41064fea9e2c5e3fb11ecaba18ad`.

### SIP quotes immediately before and after the opening marks

The follow-up retrieved the preceding five seconds on the same historical
SIP feed at each of the twelve fixed marks. All twelve latest updates were
two-sided and timestamped **7.837 to 184.380 milliseconds before** the mark.
The bid and ask prices matched the first usable archived quote after the
cutoff on all twelve dates. At least one displayed size changed on **11**
dates. The event order supports separate pre-cutoff and execution-window
quote evidence. Original local quote receipts and executable size remain
unverified.
[Quote-boundary audit](../../scripts/audit_spy_opening_quote_boundaries.py)

```bash
uv run --env-file .env python scripts/audit_spy_opening_quote_boundaries.py --fetch
uv run --no-sync python scripts/audit_spy_opening_quote_boundaries.py
shasum -a 256 data/quarantine/spy-historical-opening-quote-boundaries-v1/coverage.json
```

The private quote-boundary report has SHA-256
`6d2b226f8a29ae77d22938e3b9b8a82ba31c6a38444aa750c1be5bbef4244569`.

## Reproduction

```bash
uv run --no-sync python scripts/audit_spy_volatility_inputs.py
shasum -a 256 data/quarantine/spy-monthly-volatility-inputs-v1/coverage.json
```

The coverage receipt contains hashes for 28 local archives. Its SHA-256 is
`47ef87c977f11f51b91671e90b284d341dcf2bb46062674c1102209c6692956e`.
The collector checks the declared requests, response hashes and pagination
before rebuilding coverage. The archive stays in quarantine. No strategy
values, orders, or portfolio results were produced.

```bash
uv run --no-sync python scripts/audit_spy_distribution_notices.py --fetch
uv run --no-sync python scripts/audit_spy_distribution_notices.py
shasum -a 256 data/quarantine/spy-distribution-notices-v1/coverage.json
```

The ASX audit stores two dated listing pages and five issuer PDFs as HTTP
receipts in quarantine. The coverage report pins those receipts and the
original issuer and Alpaca evidence. Its SHA-256 is
`5715f5d27b8effbc3f27badc2d07bff733eb5a9edce4d0b4988f9430198603b8`.
