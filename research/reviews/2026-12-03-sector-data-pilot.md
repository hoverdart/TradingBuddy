# Sector ranking data pilot

The proposed monthly rule ranks eleven Select Sector SPDR funds over six months,
then compares the top three with equal weights and a development-frozen mix.
The December 2 synthetic allocation exercise in commit `81b04d8` showed why
the controls need comparable invested exposure when the account buys whole
shares. This pilot checks whether the inputs for a single historical decision
are available. The industry-level study motivates the question. Its long-short
stock portfolios differ from this long-only ETF design. [Moskowitz and Grinblatt](https://doi.org/10.1111/0022-1082.00146)

## Predeclared scope

Use the eleven funds in the September 24, 2018 Select Sector SPDR Trust
prospectus. XLC commenced operations June 19, 2018. The first possible shared
seven-month-end grid spans June through December 2018, with the next exchange
session on January 2, 2019. The calendar and listing determine the sample.
These dates serve only as a data eligibility probe. The filing establishes the
roster at its publication date. It leaves continuity and mandate history before
and after that date to be verified. The warmup spans the 2018 Communication
Services reclassification. [Trust prospectus](https://www.sec.gov/Archives/edgar/data/1064641/000119312518280145/d541977d497.htm) · [2018 trust annual report](https://www.sec.gov/Archives/edgar/data/1064641/000119312518342039/d623019dncsr.htm) · [GICS revision announcement](https://press.spglobal.com/2017-11-15-S-P-Dow-Jones-Indices-And-MSCI-Announce-Revisions-To-The-Global-Industry-Classification-Standard-GICS-R-Structure-In-2018)

| Evidence | Check |
|---|---|
| Formation marks | Require one positive finite raw SIP daily close with positive volume per fund at each of the seven month-end dates. Interpret provider day labels in New York time. Daily aggregates are a source-coverage proxy. Official closing-price provenance and point-in-time availability remain separate. |
| Next-session bar | Check one raw SIP minute bar with a positive finite opening price and positive volume at 9:32 a.m. Eastern on January 2, 2019. The probe borrows the clock used in the earlier monthly feasibility study. It does not freeze the future sector strategy's execution model. |
| Next-session quote | Count events in the five seconds starting at 9:32 a.m. Eastern. Inspect the first distinct event at the earliest timestamp. Require an unambiguous positive, uncrossed quote with positive displayed sizes. Preserve equal or duplicate timestamps explicitly. Historical event times leave receipt latency unresolved. |
| Corporate actions | Count vendor cash dividends and splits across the June–December observation span. Flag cash distributions whose payable date precedes the ex-date or is missing, and actions with missing or late vendor process dates. Issuer reconciliation and public availability remain open even if this check passes. |

Archive exact paginated responses, their request parameters, retrieval times,
and checksums under ignored quarantine storage. The published coverage summary
may include dates and aggregate counts. The pilot uses one feed throughout,
keeps gaps visible and has no ranking or scoring entry point. The existing
monthly and Huber reservations stay outside the pilot. [Alpaca bars API](https://docs.alpaca.markets/us/reference/stockbars) · [Alpaca quotes API](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Alpaca aggregation notes](https://docs.alpaca.markets/us/docs/market-data-faq)

## Observations

| Evidence | Verified result |
|---|---|
| Seven month-end marks × eleven funds | **77/77** daily observations present. The calendar dates were June 29, July 31, August 31, September 28, October 31, November 30 and December 31, 2018. |
| Exact January 2 opening minute | **10/11** bars present. In a second, single-symbol XLC request from 9:30 through 9:35 a.m., the archive returned the five surrounding minutes and still omitted 9:32. |
| Quote window | **11/11** funds had a usable first event in the prescribed window, with 1,647 events across the cohort. XLC had 58 quote updates despite the missing bar. |
| Six-month distributions | Alpaca returned 32 cash dividends and zero split records. The cash records omitted both supported payable-date fields. State Street listed 32 corresponding distributions across the eleven funds, with exact agreement on ex-date and total amount and a payable date for each. Neither this history nor the vendor process dates establishes first public availability. [State Street distribution history](https://www.ssga.com/us/en/intermediary/resources/documents/etf-dividend-distributions) |

The June 2018 prospectus also documents XLC's benchmark and launch before the
first common month-end. That supplies a dated source for XLC during the warmup.
The September prospectus and September 30 annual report document all eleven
series. Continuous roster and benchmark history still need evidence before
treating the historical cohort as stable. [June XLC prospectus](https://www.sec.gov/Archives/edgar/data/1064641/000119312518194115/d802298d485bpos.htm) · [September trust annual report](https://www.sec.gov/Archives/edgar/data/1064641/000119312518342039/d623019dncsr.htm)

The exact-minute convention has an observed gap in the first possible common
month. The quote observations support a separate prospective test of a common
quote clock. It would need a shared rule for receipt time, staleness and
displayed depth across candidate and controls, and a cash policy that
distinguishes ex-date entitlement from payable-date settlement. The 2019
quotes supply event-time evidence for this pilot. Any evaluation needs a
separately frozen design and reservation.

## Reproduction

```sh
uv run --no-sync --env-file .env python scripts/check_sector_data_pilot.py --fetch
uv run --no-sync python scripts/audit_sector_distributions.py --fetch
uv run --no-sync python scripts/check_sector_data_pilot.py
uv run --no-sync python scripts/audit_sector_distributions.py
uv run pytest tests/test_sector_data_pilot.py
```

Both offline runs reproduced the initial report output byte for byte. The
private archive contains ten paginated market requests, eleven issuer
responses and the independent wider XLC request. The two summary SHA-256
hashes are `c83ce8bee55e857af5cae315b545c2dab0aa81c63b7d951851f5918c5ac43b29`
for `coverage.json` and
`ac4771b287358c5a7695822a3502daf748db390e1b9f2759f3b8c5278db37f96`
for `issuer-comparison.json`.
