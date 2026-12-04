# Regular-way equity settlement around clearing holidays

December 4, 2026. The check used published calendars and a synthetic
cash account.

The SEC moved most U.S. broker-dealer securities transactions, including
exchange-traded funds, to T+2 on September 5, 2017. The standard switched
to T+1 on May 28, 2024. [SEC T+2 adoption](https://www.sec.gov/newsroom/press-releases/2017-68-0),
[SEC T+1 compliance guide](https://www.sec.gov/investment/settlement-cycle-small-entity-compliance-guide-15c6-1-15c6-2-204-2)

FINRA's 2019 notice gives ten trade-to-settlement pairs around Columbus
Day and Veterans Day. NSCC gives two around Columbus Day in 2025. Across
these twelve listed trade dates, counting XNYS sessions with the correct
lag still yielded a date one calendar day early in five cases.
[FINRA 2019 holiday calendar](https://www.finra.org/sites/default/files/notice_doc_file_ref/Information-Notice-122118.pdf#page=3),
[NSCC Columbus Day 2025 notice](https://www.dtcc.com/-/media/Files/pdf/2025/9/3/a9637.pdf#page=1)

| Trade date | Standard | Counting XNYS sessions | Published settlement |
| --- | --- | --- | --- |
| 2019-10-10 | T+2 | 2019-10-14 | 2019-10-15 |
| 2019-10-11 | T+2 | 2019-10-15 | 2019-10-16 |
| 2019-11-07 | T+2 | 2019-11-11 | 2019-11-12 |
| 2019-11-08 | T+2 | 2019-11-12 | 2019-11-13 |
| 2025-10-10 | T+1 | 2025-10-13 | 2025-10-14 |

The research lookup covers the twelve listed trade dates. Its input is
the New York trade date and a timezone-aware cutoff. The notices give a
publication day, so the check uses midnight Eastern at the start of the
following day as the earliest eligible cutoff. A trade date outside the
list or a cutoff before the notice is eligible leaves settlement
unresolved. [Settlement lookup](../../src/tradingbuddy/research/settlement_calendar.py)

The cash-account check posted a synthetic $100 sale dated October 10,
2025. On the October 13 exchange session the $100 was still pending and
the account rejected a $100 purchase. Advancing to October 14 moved the
credit into settled cash and allowed the purchase. The published date
and the test establish day-level synthetic behavior. The time a specific
broker makes a settlement credit spendable still requires account evidence.
[Settlement calendar tests](../../tests/test_settlement_calendar.py)

## Cash confirmation after restart

A separate synthetic sale left $100 pending after a one-share fill and
cancellation of the remaining shares. The order journal recovered that
credit. A complete account snapshot on the scheduled settlement morning
still showed the $100 pending and zero spendable cash. The afternoon
snapshot showed the pending credit gone and exactly $100 in settled cash.
The recovered account exposed the $100 for the next decision at the
snapshot's receipt time. Repeating the same snapshot produced the same
balance. [Journal recovery tests](../../tests/test_synthetic_order_journal.py)

The reconciliation matches the full pending amount for each due date.
It withheld decision cash when the snapshot showed $99 settled or when
it reported a credit clearing before its due date. This rehearsal treats
each due-date balance as a single group. A partial release within a group
requires more detailed settlement evidence.
[Snapshot reconciliation](../../src/tradingbuddy/research/synthetic_order_reconciliation.py)
