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
