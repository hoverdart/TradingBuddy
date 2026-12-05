# Closing trades and published closes in the sector sample

Full daily-bar coverage left a price-definition question. The September
2018 and January 2019 fund prospectuses identify NYSE Arca as the principal
listing exchange for all eleven funds. NYSE Arca's closing-auction price
normally sets the official close when the auction is at least a round lot.
The exchange also maintained a fallback formula for exchange-traded
products that used eligible quotes and the last sale when the auction
was absent or smaller. A missing auction can therefore coexist with an
official close. [September 2018 prospectus](https://www.sec.gov/Archives/edgar/data/1064641/000119312518280145/d541977d497.htm) · [January 2019 prospectus](https://www.sec.gov/Archives/edgar/data/1064641/000119312519019003/d685543d485bpos.htm) · [NYSE Arca methodology](https://www.nyse.com/data-insights/product-innovation-nyse-arca-official-closing-price-calculation) · [SEC approval](https://www.sec.gov/files/rules/sro/nysearca/2018/34-82907.pdf)

Compare only the same fund and session in two historical Alpaca SIP
endpoints. A candidate is a single NYSE Arca closing-trade record with a
positive price and at least 100 shares, timestamped at or after the
scheduled close on the same New York date. Alpaca identifies the venue
with `P` in its exchange metadata and the trade condition with `6`. The
endpoint retains the earliest record for each distinct price, venue and
condition tuple. The audit counts exact decimal price matches against
raw daily bars. The one-second interval describes the timestamps around
the scheduled close and serves no strategy gate. [Alpaca auctions reference](https://docs.alpaca.markets/us/reference/stockauctions-1) · [Alpaca response fields](https://docs.alpaca.markets/us/reference/stockauctionsingle-1) · [Alpaca trade conditions](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated) · [NYSE explanation of round lots](https://www.nyse.com/network/article/nyse-arca-closing-auction-enhancements)

## Findings

- From July 2018 through November 2019, 3,893 of 3,927 fund-sessions
  supplied one qualifying Arca closing trade. The remaining 34 gaps
  were in XLC (30), XLE, XLI, XLP and XLU (one each). The raw bar close
  differed from the closing-trade price on 467 of 3,893 paired records.
- Seven records on August 12, 2019 carried timestamps between about
  3 hours 51 minutes and 4 hours 8 minutes after the scheduled close.
  The other 3,886 records carried timestamps within one second. NYSE
  reported that the consolidated trade-feed disruptions began at about
  3:12 p.m. ET and continued into after-hours trading. The archive
  timestamps and outage notice do not show what a subscriber received
  by any particular decision time.
  [NYSE filing on the outage](https://www.federalregister.gov/documents/2019/09/17/2019-20012/self-regulatory-organizations-new-york-stock-exchange-llc-notice-of-filing-and-immediate)
- Every one of the six trailing formation windows lacked at least one
  qualifying Arca closing trade. The counts for July through December
  2019 were 30, 14, 5, 4, 4 and 4 gaps. The four windows beginning
  with the September 3 execution date also included the outage session.

The historical trades endpoint offered a separate check for exchange
code `P` and official-close condition `M`. The first scheduled session,
the documented outage and the final session (a scheduled early close)
gave three structurally different cases. The first ten minutes from
the scheduled close returned 181, 55 and 204 trade records across the
cohort, respectively. It returned closing-trade condition `6` for 10,
0 and 11 funds, respectively, and zero `P`/`M` records. The result
leaves the availability of messages outside those intervals and on
other sessions unresolved. [Alpaca historical trades](https://docs.alpaca.markets/us/reference/stocktrades-1)

The high-water-mark proposal still needs an explicit closing-price
definition. Official close data would have to cover auction fallback
prices and corrections, with documented availability. Complete vendor
bars establish row coverage. Their close fields carry a different
price definition in some matched cases, and August 12 shows why a
complete row alone says little about capture-time availability. There is
no signal, ranking or strategy result in this audit.

The issuer's current fund pages expose an explicitly labeled official
close. A separate prospective capture measures when each session's value
is visible through that interface. [Issuer close observations](2026-12-03-sector-official-close-source.md)

## Public NYSE reports for two sector sessions

The October 7 and 8, 2019 NYSE sample files cover all eleven funds in
the January 2019 prospectus. The text and XML copies agreed on the
security identifiers, primary and consolidated closing prices, and both
bid/ask midpoint fields. On all **22 of 22 fund-sessions**, the primary
and consolidated close agreed with the NYSE Arca closing trade in the
SIP auction archive. The raw SIP daily bar matched on **21 of 22**.
[NYSE sample files](https://ftp.nyse.com/Reference%20Data%20Samples/NYSE%20ARCA%20EOD%20ETF%20REPORT/) · [Sector fund prospectus](https://www.sec.gov/Archives/edgar/data/1064641/000119312519019003/d685543d485bpos.htm)

The one difference was XLV on October 7. Its raw SIP daily close
equaled both NYSE report midpoint fields. The primary and consolidated
close fields agreed with the closing trade. That price equality leaves
the vendor daily bar's selection rule unresolved. The two public dates
come from the exchange's sample directory. The other dates and the
original delivery clocks still lack exchange-report verification.
[Report field definitions](https://www.nyse.com/publicdocs/nyse/data/NYSE_Arca_EOD_ETF_Report_Product_Spec.pdf#page=6)

```sh
uv run --no-sync python scripts/audit_sector_nyse_eod_samples.py
shasum -a 256 data/quarantine/sector-nyse-eod-samples-v1/coverage.json
```

The report SHA-256 is
`754a296cb5226a5a9a2c13f8b98a25e62dade1a4ae2f76785583091d09e3ac6b`.
It reuses the four HTTP receipts captured by the SPY sample audit and
the two source archives from the sector closing-trade audit.
[Sector sample reconciliation](../../scripts/audit_sector_nyse_eod_samples.py)

The October 7 XLV daily close also matched the last eligible trade in
the archived SIP sequence under Alpaca's published daily conditions.
The trade came from venue `T` about 112 ms after the scheduled close
and carried the Intermarket Sweep condition. The Arca closing trade
occurred about 55 ms after the scheduled close.
[Three-case SIP trade trace](2026-12-03-spy-volatility-inputs.md#sip-trade-records-behind-the-sample-differences)

## Reproduction

The archive uses `GET https://data.alpaca.markets/v2/stocks/auctions`
with the request returned by `auction_request()` in
[`audit_sector_close_auctions.py`](../../scripts/audit_sector_close_auctions.py).
Two pages, including their raw response bytes and retrieval timestamps,
are archived under `data/quarantine/sector-close-auction-coverage-v1/`.
`uv run --no-sync python scripts/audit_sector_close_auctions.py` verifies
request and pagination integrity and reconciles the saved endpoints.
The resulting `coverage.json` SHA-256 is
`ce4bfced7658a4a4c00e27155d06dcd19979942ac29b080f2d92b87a25fdeda4`.

The trades pilot used `GET https://data.alpaca.markets/v2/stocks/trades`
with the same universe and SIP feed, replacing the date span with each
scheduled close through ten minutes after it. The three response archives
are under `data/quarantine/sector-official-close-message-pilot-v1/`.

| Session ET | Response archive SHA-256 |
| --- | --- |
| 2018-07-02 | `e1e04f97dce72dc20ab66bad632b0891baa28bbbc5657cae40bb1d827ab0d0dc` |
| 2019-08-12 | `8b2915c515b937d4a13328b0b2b158c257b9717e5df946efeaf40900de1fa30a` |
| 2019-11-29 | `43c972d0d8a0c60461880a443b175df82fef99642855895697a5dad1ff9436fa` |
