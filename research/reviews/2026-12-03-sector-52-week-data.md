# Data eligibility for the sector 52-week-high challenger

George and Hwang rank stocks using the month-end price divided by the
highest price over the trailing twelve months. Their principal portfolio
comparison uses top and bottom groups, with overlapping six-month
holdings. Their regression specification also leaves a month between
ranking and holding. The project candidate would use split-consistent
daily closes and compare a long-only, three-fund monthly rebalance with
the six-month sector rule under identical funding and execution rules.
The published study motivates the signal. The ETF universe, holding
period and long-only exposure are distinct design choices.
[George and Hwang, section I](https://www.bauer.uh.edu/tgeorge/papers/gh4-paper.pdf)

The two candidate signals require different evidence. A high-water mark
needs the entire path of closes rather than seven month-end marks.
An ordinary dividend can lower the displayed price, so a price-based
signal and a distribution-inclusive total-return signal can also order
funds differently for that reason. A later comparison must identify the
two definitions and carry actual distributions in the account ledger.
[Alpaca adjustment fields](https://docs.alpaca.markets/us/reference/stockbars)

## Coverage plan

Use the eleven Select Sector SPDR funds from the earlier pilot. XLC
began trading June 19, 2018. Using twelve complete calendar months makes
July 2019 the first possible execution month, with closes from July 2018
through June 2019. Inspect all six first-session dates from July through
December 2019 as a data inventory. These dates already appear in the
2019 execution-coverage audit and carry no new evaluation reservation.

Verify each unique scheduled XNYS daily close for both raw and split-only
SIP. Require exactly one record with a finite positive close and volume
at each New York day label. Fetch the vendor action history for the same
span. Compare the raw-versus-split close scaling across the observed
series using the existing 0.1% reconciliation convention, report
non-uniform factors, and keep any dated split evidence separate.
A vendor's split-adjusted snapshot may reflect actions after the covered
period. A single common positive multiplier preserves distance-to-high
arithmetic while still changing the nominal price and the round-lot cost.

Report formation completeness alongside the existing execution bars and
five quote-cutoff checks. Keep original receipt times unresolved. No
52-week high, ranking, portfolio or result is calculated.
[XLC listing record](https://www.ssga.com/us/en/individual/etfs/state-street-communication-services-select-sector-spdr-etf-xlc) · [2019 execution coverage](2026-12-03-sector-monthly-coverage.md)

## Findings

All 3,927 expected daily closes across 357 sessions and 11 funds were
present in each of the raw and split-only SIP archives. Each of the six
execution dates had a complete trailing window for every fund.

| Execution session ET | First formation session ET | Last formation session ET | Closes per fund |
| --- | --- | --- | ---: |
| 2019-07-01 | 2018-07-02 | 2019-06-28 | 250 |
| 2019-08-01 | 2018-08-01 | 2019-07-31 | 251 |
| 2019-09-03 | 2018-09-04 | 2019-08-30 | 250 |
| 2019-10-01 | 2018-10-01 | 2019-09-30 | 251 |
| 2019-11-01 | 2018-11-01 | 2019-10-31 | 251 |
| 2019-12-02 | 2018-12-03 | 2019-11-29 | 250 |

The vendor action response contained 55 cash dividends and no
unit-changing records in the formation span. For XLB, XLE, XLK, XLU
and XLY every raw close was within 0.1% of twice the matching split-only
close. The other six series matched exactly. Those five funds are the
same funds for which State Street made a 2-for-1 split effective for
trading on December 5, 2025. The near-uniform scaling shows why a
current historical snapshot requires care when reconstructing old
nominal share costs. The small discrepancies also leave exact ties and
near ties sensitive to rounding. [State Street split announcement](https://investors.statestreet.com/investor-news-events/press-releases/news-details/2025/State-Street-Investment-Management-Announces-Share-Splits-for-Five-Select-Sector-SPDR-ETFs/default.aspx)

All six execution dates had the exact 9:32 a.m. ET minute for all eleven
funds. The same dates yielded 3, 4, 6, 4 and 4 complete quote vectors
at one through five seconds after 9:32, respectively. The quote tape
leaves original receipt times unknown. Alpaca labels daily bars at New
York midnight and documents that a market center official-close message
does not update its bar. Coverage therefore establishes the presence of
vendor daily closes. An official-auction close and its publication time
would need their own evidence. The historical counts leave the execution
clock, evaluation window and funding rule undecided.
[Alpaca bar and trade-condition rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated) · [2019 quote coverage](2026-12-03-sector-monthly-coverage.md)

The companion audit found 34 missing NYSE Arca closing trades and
467 exact price differences where both endpoints had a record. Four
formation windows also include a documented consolidated-tape outage.
[Closing-trade reconciliation](2026-12-03-sector-close-auctions.md)

The first three daily windows cross the September 2018 sector mandate
change. The affected funds and their verified pre-change holdings are
documented in the [mandate-window audit](2026-12-03-sector-mandate-change.md).

## Reproduction

`uv run --no-sync --env-file .env python scripts/audit_sector_high_coverage.py --fetch`
archives missing vendor pages. The same script with no flags verifies
and reads the local pages, including the pinned 2019 execution-coverage
receipt. The archived `coverage.json` has SHA-256
`b01b7dd387acf04fa4e012e1de9fff56dac4e9bfbef9c9df71994b2caff71bc9`.
The source archives and receipt are under the ignored quarantine tree.
