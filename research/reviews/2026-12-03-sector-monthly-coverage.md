# 2019 sector data coverage across twelve monthly decisions

Use the first regular exchange session of every month in 2019, the first
full calendar year after the last fund in the cohort began trading. Keep the
eleven symbols, raw SIP feed, 9:32 a.m. Eastern minute and five-second quote
window from the January pilot. The dates come from the exchange calendar and
the fund roster. Treat this period as a data audit and leave any evaluation
reservation unresolved. The January prospectus and the March and September
2019 trust reports attest to the eleven-fund roster at dated points.
[January pilot](2026-12-03-sector-data-pilot.md) · [January prospectus](https://www.sec.gov/Archives/edgar/data/1064641/000119312519019003/d685543d485bpos.htm) · [March trust report](https://www.sec.gov/Archives/edgar/data/1064641/000119312519162649/d690357dncsrs.htm) · [September trust report](https://www.sec.gov/Archives/edgar/data/1064641/000119312519307136/d818899dncsr.htm)

## Checks fixed before collection

For each first session, require seven consecutive completed month-end dates
from the preceding seven calendar months for every fund. Across twelve
decisions these windows require eighteen unique dates from June 2018 through
November 2019. Check raw daily close and volume for presence. These aggregates
leave official close provenance and original availability open.

Check the exact opening minute for each fund and the joint latest SIP quote
vector at one, two, three, four and five seconds after that minute begins.
Keep the January eligibility rules, including the two-second event-age
limit, and treat a conflicting latest timestamp as unavailable. Compare
coverage across all five cutoffs. A missing minute or quote stays in the
denominator. The archive can establish event-time availability. The software's
original receipt times remain unknown.
[Quote-clock rules](2026-12-03-sector-quote-clock.md) · [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1)

Reuse and verify the nine original January-pilot market snapshots. Archive
the other 33 paginated requests in a separate quarantine directory. No
signals, allocation targets or account outcomes enter this audit.

## Results

All **198/198** unique fund and month-end observations were present.
That supplies the seven required dates for every scheduled decision. The
exact opening minute was present for **131/132** fund-session observations.
January 2 XLC was the sole missing bar, so eleven of twelve months had a
complete opening-minute set.

| Seconds after 9:32 a.m. Eastern | Complete eleven-fund months | Usable fund-session observations |
|---:|---:|---:|
| 1 | 7/12 | 127/132 |
| 2 | 10/12 | 130/132 |
| 3 | 10/12 | 130/132 |
| 4 | 8/12 | 128/132 |
| 5 | 10/12 | 130/132 |

Waiting changed which months passed. On March 1, XLRE had a usable
observation at two seconds, aged out at three and four seconds, and passed
again at five. The two-second cutoff missed September and December on
conflicting latest events. The five-second cutoff missed August and
November on stale events. All five cutoffs remain descriptive diagnostics.

Comparing the raw records at each ambiguous timestamp showed six cutoff
conflicts. Four differed in at least one bid, ask or size field. Two
differed only in exchange fields. The stated equality rule blocks both
cases. A future study that relies on exchange identity needs to preserve
those fields when reconstructing the quote clock.

The next synthetic rehearsal can apply one eligibility decision before
computing any order quantities. If any required quote fails, every arm
carries its existing shares through the scheduled monthly rebalance. Cash
credits follow their existing settlement dates and the missed rebalance is
recorded. A later update can contribute to a subsequent scheduled decision.
This keeps individual arms from selecting different sample months based on
what they happen to hold. The in-session IEX trial addresses receipt timing
separately. Dividend first-publication evidence, spreads and the ability to
execute each arm remain open.

## Reproduction

```sh
uv run --no-sync --env-file .env python scripts/audit_sector_monthly_coverage.py --fetch
uv run --no-sync python scripts/audit_sector_monthly_coverage.py
uv run pytest tests/test_sector_monthly_coverage.py
```

The audit verified nine reused requests and collected 33 new requests, each
with one terminal page. The offline replay reproduced the report output byte
for byte. The private `coverage.json` SHA-256 is
`701ced877904c8aa34877103828aaabab71dea32aaf64d4946551d01b33b1739`.
