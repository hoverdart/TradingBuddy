# How the 2018 sector rebalance affects formation windows

XLC started trading on June 19, 2018, ahead of the September sector
reclassification. The Trust's June supplement specified that some
stocks would be held concurrently in XLC and in either XLK or XLY until
the affected funds and indexes rebalanced after the September 21 close.
September 24 was the first regular session under the new definitions.
GICS Direct had a separate September 28 implementation date. ICE's
equal-sector index methodology used ten funds through September 21 and
first included all eleven on September 24. [Trust June supplement](https://www.sec.gov/Archives/edgar/data/1064641/000119312518196887/d578872d497.htm) · [Trust annual report](https://www.sec.gov/Archives/edgar/data/1064641/000119312518342039/d623019dncsr.htm) · [GICS Direct announcement](https://press.spglobal.com/2017-11-15-S-P-Dow-Jones-Indices-And-MSCI-Announce-Revisions-To-The-Global-Industry-Classification-Standard-GICS-R-Structure-In-2018) · [NYSE Equal Sector Weight methodology](https://www.ice.com/publicdocs/data/NYSE_Equal_Sector_Weight_Index_Methodology.pdf)

## Holdings evidence

The June 30 schedules confirm simultaneous holdings in four companies
named in the classification notice. The percentages below divide the
market value of the matched share classes by the relevant fund's net
assets on the same statement date. Alphabet includes classes A and C.
Facebook and Comcast use class A. The four-company sample is a lower
bound on overlap. [June holdings schedules](https://www.sec.gov/Archives/edgar/data/1064641/000119312518259922/d594444dnq.htm) · [Classification examples](https://press.spglobal.com/2018-01-11-S-P-Dow-Jones-Indices-And-MSCI-Announce-Select-List-Of-Companies-Changing-Due-To-Revisions-To-The-GICS-R-Structure-In-2018)

| June 30, 2018 shared holdings | Weight in XLC | Weight in other fund |
| --- | ---: | ---: |
| Alphabet and Facebook, also held by XLK | 43.39% | 17.71% of XLK |
| Comcast and Netflix, also held by XLY | 9.01% | 10.77% of XLY |
| Combined XLC weight for these four names | 52.40% | |

The same positions accounted for 49.43% of XLC net assets on September
30. A later securities filing confirms XLK and XLY removed the stocks
reclassified as Communication Services at the rebalance. The 2018
holdings schedules provide snapshots at their statement dates. Their
EDGAR acceptance times are a separate part of the evidence. The June
schedule was accepted August 28 at 14:25:02 UTC and the September
schedule was accepted December 4 at 20:02:07 UTC. The transition
supplement was accepted June 19 at 20:18:05 UTC. Any use of the snapshots
as contemporaneous features would require availability evidence.
[September holdings schedule](https://www.sec.gov/Archives/edgar/data/1064641/000119312518342039/d623019dncsr.htm) · [October filing confirming the rebalance](https://www.sec.gov/Archives/edgar/data/72971/000138713118005740/wfcr1180-424b2_102618.htm) · [SEC submission metadata](https://data.sec.gov/submissions/CIK0001064641.json)

The issue recurred without a new ETF launch. The December 2022 holdings
schedule lists Visa and Mastercard in XLK. S&P and MSCI implemented the
payment-processing reclassification after March 17, 2023. The March 31
holdings schedule puts both companies in XLF, at a combined 15.2% of net
assets using the report's stated rounded weights. That later event is
context for future work and sits outside the 2018–2019 coverage grid.
[December 2022 holdings](https://www.sec.gov/Archives/edgar/data/1064641/000175272423046947/NPORT_J912_64811701_1222.htm) · [S&P/MSCI 2023 change](https://press.spglobal.com/2022-03-31-S-P-DOW-JONES-INDICES-AND-MSCI-ANNOUNCE-REVISIONS-TO-THE-GLOBAL-INDUSTRY-CLASSIFICATION-STANDARD-GICS-R-STRUCTURE-IN-2023) · [March 2023 holdings](https://www.sec.gov/Archives/edgar/data/1064641/000119312523159706/d471856dncsrs.htm)

## Exposure across the existing sample

The mandate-window audit uses the Trust's after-close date and the two
existing date inventories. Counts are per fund. The January window for
the six-month proposal uses seven month-end marks, including the starting
mark. The 52-week proposal uses every scheduled daily close in the
twelve completed calendar months.

| Formation grid | Windows crossing the change | Pre-change marks in those windows | First window fully after the change |
| --- | --- | --- | --- |
| Seven month-end marks | Jan 2, Feb 1 and Mar 1, 2019 (3 of 12) | 3, 2, 1 | Apr 1, 2019 |
| Twelve calendar months of daily closes | Jul 1, Aug 1 and Sep 3, 2019 (3 of 6) | 58, 37, 14 | Oct 1, 2019 |

These tags qualify the interpretation of the prices. A fixed eleven-fund
portfolio could hold the same issuer through multiple sector sleeves
during the transition. A historical sector benchmark and a portfolio of
eleven tradeable tickers answer different questions for that interval.
The audit leaves both candidate protocols and their evaluation windows open.
[Monthly coverage](2026-12-03-sector-monthly-coverage.md) · [Daily coverage](2026-12-03-sector-52-week-data.md)

`uv run --no-sync python scripts/audit_sector_mandate_windows.py`
rebuilds the tags. `--fetch` archives the SEC submission metadata if
needed. The ignored `scope.json` receipt SHA-256 is
`3b5c7ce30879a19572f497837db020159a27af775ff6723e43d2a1f00032a665`.
