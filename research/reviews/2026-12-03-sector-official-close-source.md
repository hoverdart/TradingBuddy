# Tracking the sector funds' official closing prices

State Street's fund pages label `Closing Price` as the price reported by
the primary listing exchange. The price has its own `Fund Market Price`
date, which can differ from the NAV date. The XLC fund-data workbook
contains a dated premium/discount series, and the NAV-history workbook
contains dated NAV, shares outstanding and total assets. The issuer
describes the premium/discount series using the closing bid/ask midpoint,
a separate field from the official close. Neither workbook supplies a
historical official-close column. [State Street XLC fund page](https://www.ssga.com/us/en/individual/etfs/state-street-communication-services-select-sector-spdr-etf-xlc) · [Premium/discount workbook](https://www.ssga.com/library-content/products/fund-data/etfs/us/pdhist-us-en-xlc.xlsx) · [NAV workbook](https://www.ssga.com/library-content/products/fund-data/etfs/us/navhist-us-en-xlc.xlsx)

NYSE's historical TAQ Closing Prices specification defines its `Last`
field as the final trade price, with a carry-forward when the security
did not trade. NYSE's EOD ETP report lists separate consolidated and
primary-exchange close fields and gives an approximate evening delivery
time. Its public schema leaves fallback coverage and per-record
publication timestamps to be verified. The Arca Integrated Feed's stock
summary documents an exchange `Close` and a matching-engine source
timestamp. The timestamp and actual delivery to a subscriber are
different observations. The 2018–2019 licensed records for either product
were unavailable to this audit. [2019 TAQ Closing Prices specification](https://www.nyse.com/publicdocs/nyse/data/Closing_Prices_Client_Spec_v1.3.pdf#page=5) · [NYSE Group EOD ETP report specification](https://www.nyse.com/publicdocs/nyse/data/NYSE_Arca_EOD_ETF_Report_Product_Spec.pdf) · [2019 TAQ integrated feed specification](https://www.nyse.com/publicdocs/nyse/data/TAQ_XDP_Products_Client_Spec_v2.2c.pdf#page=42) · [NYSE historical Arca availability](https://www.nyse.com/market-data/academics)

A subsequent SPY check verified NYSE's two public October 2019 EOD
report samples. The text and XML reported the same primary and
consolidated close for SPY on both dates. The two samples establish
which fields the archive carries. Complete historical sector coverage
and original delivery times remain open.
[Public EOD sample review](2026-12-03-spy-volatility-inputs.md#public-nyse-eod-report-samples)

## First observations and schedule

An initial run between 1:51:53 and 1:51:55 a.m. ET on December 4
successfully downloaded and parsed all eleven issuer pages. Every page
still labeled its close December 2, one session earlier than the latest
completed December 3 session. A separately triggered LaunchAgent run
returned the same session labels for all eleven funds. The runs prove
that the available responses were stale at those receipt times. The first
publication time remains unknown.

Two read-only local LaunchAgents are scheduled for 8:45 a.m. and
6:15 p.m. ET on each of the 22 trading days from December 4 through
January 6. The pre-open target is the most recent completed session.
The after-close target is that day's session. A successful HTTP capture
can still contain a stale close. Each archived response includes the
request time, actual receipt time and a content hash. The audit uses the
first receipt of an observed price version as its availability time and
keeps later changes under their own receipt times. The two checks give
observation bounds and leave any publication between checks unresolved.

Run `uv run --no-sync python scripts/observe_sector_closes.py audit`
to review the private quarantine archive. `--as-of` limits the audit to
responses received by a supplied timezone-aware timestamp. The two
LaunchAgent labels are `org.tradingbuddy.sector-closes-before-open-202612`
and `org.tradingbuddy.sector-closes-after-close-202612`.

The observation window supplies prospective timing evidence. Historical
official closes and original receipt timestamps remain unresolved.
[Historical auction reconciliation](2026-12-03-sector-close-auctions.md)

## December 4 late launch and recovery

The 6:15 p.m. Eastern issuer jobs ran at 6:37 p.m. The Mac's power
log shows battery sleep across the scheduled time and a maintenance
wake at `23:37:25 UTC`. The existing `caffeinate -s` assertion applies
on AC power. Over the next two seconds, the SPY request and all eleven
sector requests recorded `ConnectionError`. Each failed request remains
in its original archive with its actual receipt clock. There is no
issuer response at the scheduled time.

Manual sector recovery at `03:06:32–03:06:34 UTC` on December 5
returned HTTP 200 for all eleven funds. Every closing-price field
still showed December 3. After the collector update, the deployed script
returned HTTP 200 for SPY and all eleven sector funds at
`03:08:48–03:08:49 UTC`. Each field again showed December 3. The sector
audit through that time counted 55 verified observations and 11 failed
observations across the full archive. The SPY version audit had zero
verified December 4 prices and SHA-256
`1ac0ce8027d79648acb351a095b38bf27a93dcfcc5f4f53e4192be85988c1ecb`.

The deployed collector retries transient connection or server failures
once after five seconds, with a new HTTP session. It starts the retry
only while the scheduled window and Eastern date still apply. Each
attempt has its own archive receipt. A valid response with an older
close remains an observation of that older date. Tests exercise
recovery, persistent errors, stale fields and a retry that would start
after the open. The two deployed live checks succeeded on their first
requests. [Issuer close collector](../../scripts/observe_sector_closes.py)
