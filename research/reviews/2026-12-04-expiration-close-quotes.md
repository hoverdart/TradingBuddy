# Monthly expiration and closing quote conditions

C10 asks whether a future late-day XLF decision needs a new
quote check near the close on standard monthly options expiration
days. Ni, Pearson and Poteshman study how underlying stock prices
cluster around option strikes at expiration. The proposed quote
check tests a separate question using underlying equity book
updates. [Ni, Pearson and Poteshman](https://doi.org/10.1016/j.jfineco.2004.08.005)

## Historical observation design

The OCC calendar identifies October 16 and November 20 as the
two monthly expiration Fridays before December 18. Each date is
paired with the full session one week earlier, October 9 and
November 13. On each date the audit compares 3:49–3:50 with
3:59–4:00 p.m. Eastern for SPY and XLF. The upper endpoints are
excluded. The final window ends at NYSE Arca's scheduled equity
close. Weekly options can also expire on comparison Fridays.
[OCC 2026 expiration calendar](https://www.optionseducation.org/getcontentasset/78d096fb-a61e-4120-b84a-35b631b58c4b/dfc3d011-8f63-43f6-9ed8-4b444333a1d0/2026-expiration-calendar-12-16-final.pdf) · [NYSE Arca trading hours](https://www.nyse.com/trade/hours-calendars)

NYSE Arca begins publishing closing imbalances at 3:00 p.m.
Eastern and starts its closing auction freeze at 3:59 p.m.,
the start of the final quote window. Alpaca lists 3:50 p.m.
Eastern as the start of its rejection window for `cls` orders.
Any future decision using those broker-routed auction orders
would therefore need an earlier observation than the final
quote window. The exact validity of a submission at the broker
boundary remains unresolved.
[NYSE Arca auction schedule](https://www.nyse.com/trade/auctions) · [Broker clock review](2026-12-04-c3-price-mark-receipts.md)

Each second contributes at most one spread from its latest
unambiguous two-sided book. The audit leaves gaps in the series
when no eligible book is present. It compares the change in
median spread from the reference minute to the final minute
on each date. IEX and SIP were requested and retained separately.
These are exchange event-time observations from later historical
retrievals.
[Historical quotes API](https://docs.alpaca.markets/us/reference/stockquotes-1) · [C10 audit](../../scripts/audit_expiration_close_quotes.py)

## Historical observations

All 16 symbol-windows per feed supplied eligible books. IEX
returned 130,219 records across 23 pages and supplied 933 of 960
eligible seconds. SIP returned 242,573 records across 34 pages
and supplied 945 of 960 eligible seconds.

| Expiration | Feed | ETF | Expiration final minus reference (bp) | Comparison final minus reference (bp) | Difference between dates (bp) |
| --- | --- | --- | ---: | ---: | ---: |
| October 16 | IEX | SPY | +0.458 | +0.193 | +0.265 |
| October 16 | SIP | SPY | −0.0003 | −0.128 | +0.128 |
| October 16 | IEX | XLF | −0.004 | +0.002 | −0.006 |
| October 16 | SIP | XLF | −0.004 | +0.002 | −0.006 |
| November 20 | IEX | SPY | −0.268 | +0.663 | −0.931 |
| November 20 | SIP | SPY | −0.215 | −0.0002 | −0.215 |
| November 20 | IEX | XLF | +0.012 | −0.004 | +0.016 |
| November 20 | SIP | XLF | +0.012 | −0.004 | +0.016 |

Relative to the comparison day, SPY's final-minute spread
change was higher in October and lower in November on both
feeds. XLF's within-session median changed by less than 0.02 bp
in all eight feed-date cases. The XLF IEX gaps still varied
within a session. On October 16 the longest gap fell from
2.297 s in the reference minute to 1.038 s in the final minute.
Two pairs establish coverage and describe the quotes around these
clocks. The role of expiration and the original local receipt
times remain unresolved.

The two reports are retained under
`data/quarantine/expiration-close-quotes-v1/` in the private
forward archive.

| Report | SHA-256 |
| --- | --- |
| IEX | `3dddf826b6ce9db3211e036fc36a59f893deaf5b114df762435d2c6540305721` |
| SIP | `16e6fea744b18e64d32745976ff0c683ac5cd7297937bc7b796a846fb0275d03` |

```sh
uv run --no-sync python scripts/audit_expiration_close_quotes.py --feed iex --retain
uv run --no-sync python scripts/audit_expiration_close_quotes.py --feed sip --retain
```

## NYSE Arca closing auction prints

The auction audit requested the minute starting at the scheduled
4:00 p.m. Eastern close on the same four Fridays. For each ETF
and date, Alpaca's historical auctions and trades endpoints each
returned one eligible NYSE Arca closing print. Both endpoints
agreed on all eight exchange-reported timestamps, share counts,
and prices. These endpoints read the same SIP feed. The receipt
clocks in the archive record the later API retrievals.
[Auctions endpoint](https://docs.alpaca.markets/us/reference/stockauctions-1) · [Trades endpoint](https://docs.alpaca.markets/us/reference/stocktrades-1) · [Auction audit](../../scripts/audit_expiration_close_auctions.py)

| Friday | SPY shares | SPY event time after close (ms) | XLF shares | XLF event time after close (ms) |
| --- | ---: | ---: | ---: | ---: |
| October 9 | 1,111,233 | 337.181 | 2,373,208 | 55.049 |
| October 16 | 2,721,956 | 324.822 | 2,102,824 | 56.475 |
| November 13 | 1,029,476 | 206.117 | 1,047,416 | 19.628 |
| November 20 | 3,655,839 | 243.090 | 6,026,508 | 91.631 |

SPY auction share counts were higher on both monthly expiration
Fridays than on their respective comparison dates. XLF share
counts were lower in the October pair and higher in the November
pair. All eight event timestamps followed the scheduled close,
so these observations describe completed auctions after the
pre-close quote windows. The original local receipt times remain
unobserved.

Measuring auction interest before the close would require Arca
imbalance records for the study sessions. NYSE publishes that
product separately. An older public packet sample established
the closing-message format and contained no SPY or XLF
imbalance messages. The four study dates have no imbalance
receipts in this audit.
[NYSE TAQ order imbalances](https://www.nyse.com/market-data/historical/taq-order-imbalances) · [Public packet sample review](2026-12-04-arca-opening-imbalance.md#public-packet-sample-from-june-2018)

The eight endpoint responses and replay report are retained under
`data/quarantine/expiration-close-auctions-v1/` in the private
forward archive. The report SHA-256 is
`d69f154e4e06f3161d6d73736d7027b19488b8b44ce0b7875abd545b149d636c`.

```sh
uv run --no-sync python scripts/audit_expiration_close_auctions.py --retain
```

## Historical option catalog coverage

Alpaca's option-contracts endpoint returned 2,008 inactive
contracts under the exact SPY and XLF roots across the four
study dates. Of those, 1,645 had an open-interest value dated
to the preceding exchange session. The remaining 363 had
neither an open-interest value nor a date. The audit preserved
those missing fields. Both comparison Fridays had contracts
expiring that day for each ETF.
[Alpaca option-contracts endpoint](https://docs.alpaca.markets/us/reference/get-options-contracts) · [Coverage audit](../../scripts/audit_expiration_open_interest.py)

| Expiry | Open-interest source session | SPY dated / listed | XLF dated / listed |
| --- | --- | ---: | ---: |
| October 9 | October 8 | 291 / 366 | 58 / 74 |
| October 16 | October 15 | 394 / 474 | 88 / 104 |
| November 13 | November 12 | 269 / 342 | 66 / 76 |
| November 20 | November 19 | 390 / 474 | 89 / 98 |

These are later catalog retrievals, one page per ETF and expiry.
The effective dates identify the day of the open-interest data.
The original publication and local receipt clocks remain
unobserved. Any prospective use needs its own receipt before
the chosen decision time. Coverage applies to the returned
contracts under the two roots.

The private archive under `data/quarantine/expiration-open-interest-v1/`
retains the eight endpoint responses. The report SHA-256 is
`a399d032e19d4eb5cb24ecb5e10cbe2fa337abfd04381357549b1e13cd3a3b5a`.

```sh
uv run --no-sync python scripts/audit_expiration_open_interest.py
```

## December comparison

December 18 and December 11 are the fixed prospective Friday pair.
The December 18 monthly expiration coincides with the scheduled SPY
ex-date and quarterly Select Sector index reweighting. The Russell US
Indexes reconstitution takes effect after the December 11 equity close.
The pair compares two distinct sets of scheduled events. A study of the
monthly-expiration effect needs a reference without a coincident
reconstitution and observations in non-quarterly months.
[OCC expiration calendar](https://www.optionseducation.org/getcontentasset/78d096fb-a61e-4120-b84a-35b631b58c4b/dfc3d011-8f63-43f6-9ed8-4b444333a1d0/2026-expiration-calendar-12-16-final.pdf) · [State Street SPY schedule](https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/SPDR_Dividend_Distribution_Schedule.pdf#page=3) · [S&P Select Sector methodology](https://www.spglobal.com/spdji/en/documents/methodologies/methodology-sp-us-indices.pdf#page=13) · [FTSE Russell schedule](https://www.lseg.com/en/media-centre/press-releases/ftse-russell/2026/ftse-russell-announces-december-2026-russell-us-indexes-reconstitution-schedule)

### Listed option series

OCC Series Search reported SPY and XLF contracts with both
December expiration dates in the December 4 preflight. This
confirms that the comparison Friday also has listed options
expiring that day. Each contract is identified by root, expiry,
strike and side. The inventory keeps the exact underlying root
counts separate from other roots returned in the search.
[OCC Series Search batch documentation](https://www.theocc.com/market-data/market-data-reports/other-market-data-info/batch-processing/series-search-batch-processing) · [Series audit](../../scripts/audit_expiration_option_series.py)

| Expiry | SPY calls | SPY puts | XLF calls | XLF puts |
| --- | ---: | ---: | ---: | ---: |
| December 11 | 193 | 193 | 38 | 38 |
| December 18 | 262 | 262 | 64 | 64 |

The local receipts arrived at 20:06:33.857641 UTC for SPY and
20:06:33.651726 UTC for XLF. OCC's public series file gives a
contract expiration date and open-interest values but supplies
no effective date for those values. The audit keeps the source
date unresolved and reports series counts. OCC's separate public
daily open-interest CSV returned monthly totals by broad product
category for the probed dates. Measuring strike-level open
interest as of a particular market day needs a dated source.
[OCC Daily Open Interest download](https://www.theocc.com/market-data/market-data-reports/other-market-data-info/batch-processing/daily-open-interest) · [Cboe open-interest convention](https://datashop.cboe.com/faqs)

The two original bodies and report are retained under
`data/quarantine/expiration-option-series-v1/2026-12-04/` in
the private forward archive. The report SHA-256 is
`dd0fc8b2c908b6531174f8334ed103b0053a5ccae43a99c5fe6f1e72701d7eed`.

The scheduled December 11 and 18 OCC requests start at 3:42 p.m.
Eastern. The records must arrive before the 3:49 p.m. reference
window. The private runtime reproduced the preflight before the
job was loaded. Both scheduled snapshots are pending.

```sh
uv run --no-sync python scripts/audit_expiration_option_series.py --observation 2026-12-04
```

### Dated open interest before the quote window

The December 4 active-contract snapshot matched all 1,114 OCC
contracts across both expiries and underlyings. A separate check
normalized OCC's root, expiry, side and strike into Alpaca's
contract symbol and matched each identity in the original bodies.
The 925 populated open-interest values all carried a December 2 effective date,
one exchange session earlier than December 3, the latest
completed session. Another 189 had neither value nor date.
The four full responses arrived from 20:12:57.437272 through
20:12:58.825846 UTC on December 4. The recorded receipt times
therefore establish when the dated catalog was available. They
do not change the effective dates of its values.
[Alpaca option-contracts endpoint](https://docs.alpaca.markets/us/reference/get-options-contracts) · [Dated coverage audit](../../scripts/audit_expiration_open_interest.py)

The report SHA-256 is
`827f7a83be702c4084ba99eaff09f31598bee970ff385054a0cd048b807cfb7e`.
The private forward archive retains each original response under
`data/quarantine/expiration-open-interest-v1/prospective/2026-12-04/`.

The December 11 and 18 dated catalog checks are set for
3:44 p.m. Eastern. Each requests the active contracts expiring
that day. Coverage is visible to this audit only when the last
page arrives before 3:49 p.m. Both same-day checks are pending.

```sh
uv run --no-sync python scripts/audit_expiration_open_interest.py --observation 2026-12-04
```

### Original IEX receipt collection

Each date uses the same two scheduled capture windows. Each IEX
subscription requests SPY and XLF, starts ahead of its measured
minute, and records original local frame receipt times. The
capture includes a preceding minute and ten seconds of grace.
The spread readout uses only the two measured minutes and only
books received by the end of their own event second.

| Clock | Launch Eastern | Measure Eastern | Receipt grace ends Eastern |
| --- | --- | --- | --- |
| Reference | 3:47 p.m. | 3:49–3:50 p.m. | 3:50:10 p.m. |
| Final | 3:57 p.m. | 3:59–4:00 p.m. | 4:00:10 p.m. |

On each date the 4:04 p.m. Eastern readout verifies the raw
frames and subscription acknowledgement, reports time gaps and quote age
from receipt times, and compares medians when each symbol has
eligible samples in both sessions and both windows. A replay
fixture kept a late-closing manifest hidden at an earlier audit
cutoff and excluded the quote stamped exactly at 4:00. An empty
symbol minute retained zero eligible seconds. All four live
windows are pending.
[Capture and readout](../../scripts/observe_expiration_close_quotes.py)

```sh
uv run --no-sync python scripts/observe_expiration_close_quotes.py audit
```

### Shared SPY quote on December 11

C10 records the IEX stream while the Russell study takes an IEX REST
snapshot for IWM and SPY. The shared SPY readout verifies both
archives and looks for the REST book in the corresponding 3:49–3:50
and 3:59–4:00 p.m. Eastern stream minutes. The identity includes the
nanosecond event time, both venues, prices and sizes, tape, and quote
conditions. [Alpaca REST quote endpoint](https://docs.alpaca.markets/us/reference/stocklatestquotes-1) · [Alpaca WebSocket quote schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#quotes)

The readout reports the first exact stream receipt and whether it was
visible by the REST response or the common cutoff. It counts other
records at the same event timestamp and newer stream timestamps already
visible when REST returned. Those counts describe the retained windows.
The readout is scheduled for 4:06 p.m. Eastern and uses the two existing
collectors' files. The December 11 market comparison is pending.
[Shared SPY receipt audit](../../scripts/audit_shared_spy_close_quote.py)

### Delayed SIP auction collection

At 4:25 p.m. Eastern on December 11 and 18, a scheduled audit
retrieves the completed 4:00–4:01 p.m. SIP auction and trade
records. Each date gets its own raw archives and report under
`data/quarantine/expiration-close-auctions-v1/`. The job checks
the New York session date and clock before allowing retrieval.
The private runtime reproduced the historical report before the
job was loaded. Both scheduled retrievals are pending.
[Auction audit](../../scripts/audit_expiration_close_auctions.py)

```sh
uv run --no-sync python scripts/audit_expiration_close_auctions.py --session 2026-12-11
uv run --no-sync python scripts/audit_expiration_close_auctions.py --session 2026-12-18
```

## February non-quarterly comparison

The next pair is fixed at February 12 and February 19, 2027. OCC marks
February 19 as a standard monthly expiration. February 12 follows
the existing rule of using the full Friday one week earlier. February
is the first subsequent month outside the quarterly Select Sector
reweighting cycle and January's annual equity LEAPS expiration. The
actual listed series on both Fridays will be checked at collection.
[OCC expiration calendar](https://www.optionseducation.org/getcontentasset/210094f5-fac1-48e2-a148-74c52d8ea628/dfc3d011-8f63-43f6-9ed8-4b444333a1d0/2027-expiration-calendar.pdf) · [S&P Select Sector rebalance schedule](https://www.spglobal.com/spdji/en/education/article/faq-sp-dow-jones-indices-june-2024-quarterly-rebalance-of-the-technology-select-sector-index/)

The February 19 session follows a four-session equity week due to the
February 15 holiday. The BLS calendar lists the Producer Price Index
at 8:30 a.m. on February 12 and Major Work Stoppages at 10:00 a.m. on
February 19, both Eastern. The pair measures quote and auction
conditions in the respective sessions, with those calendar differences
retained for interpretation. [NYSE holiday calendar](https://www.nyse.com/trade/hours-calendars) · [BLS February calendar](https://www.bls.gov/schedule/2027/02_sched.htm)

Both dates use the two December IEX windows and the same historical
SIP auction check. The OCC and Alpaca options receipts document listed
roots and dated open interest before the reference minute.

| Job | Scheduled time Eastern |
| --- | --- |
| OCC series inventory | 3:42 p.m. |
| Alpaca options catalog | 3:44 p.m. |
| IEX reference capture | 3:47 p.m. |
| IEX final-minute capture | 3:57 p.m. |
| IEX receipt readout | 4:04 p.m. |
| Historical SIP auction check | 4:25 p.m. |

The February readout compares only the February sessions and retains
its reports in `reports/2027-02` inside the existing private IEX archive.
The fixture reproduced the receipt boundary at the February close.
The live February evidence is pending.

```sh
uv run --no-sync python scripts/observe_expiration_close_quotes.py audit --pair 2027-02
```

The December 5 Mac preflight verified all 12 February triggers and
replayed the December pre-window report exactly. The public OCC and
NYSE responses were retained. The scheduled BLS entries were checked
on the public calendar, and the private HTTP probe returned 403. The
private `expiration-february-setup-v1/20261205T164036636613Z/preflight.json`
receipt has SHA-256
`1f0173f1b34b741adbeb7bb1413815f9b320a58c9aceb4a0caf254a75fdeb40b`.
