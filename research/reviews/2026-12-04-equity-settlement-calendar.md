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

The research lookup covers the listed trade dates, including the four
additional 2026 dates below. Its input is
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

## 2026 double settlement days

NSCC's holiday notices give exact dates for regular-way equity and ETF
trades. The October 9 and October 12 trades both settle on October 13.
The November 10 and November 11 trades both settle on November 12.
Each holiday was an exchange trading session. With these four dates
included, counting XNYS sessions alone resolves seven of the sixteen
published pairs one calendar day too early.
[NSCC Columbus Day notice](https://files.dtcc.com/download/assets/a9824/f3f7da2eb14811f189eac6d844b54df3#page=1) · [NSCC Veterans Day notice](https://files.dtcc.com/download/assets/a9837/4e1ad20ac81311f1bc5496aa4f97f152#page=1)

In the fixture, two sales on separate trade dates add two credits with
the same settlement date. Earlier proceeds remain pending during the
bank-holiday exchange session. Advancing the simulated account to the
published settlement day releases both credits once. A real broker
account still needs its own cash receipt to establish intraday access.
[Settlement tests](../../tests/test_settlement_calendar.py)

The anticipated DTC schedule marks December 25 closed. The anticipated
NSCC 2027 schedule also marks January 1 closed, while its Columbus Day
and Veterans Day entries carry service-restriction footnotes. Applying
the first-business-day delivery rule to the year-end calendars suggests
December 28 for a December 24 trade and January 4 for a December 31
trade. The lookup reserves those dates for a notice with explicit pairs.
[DTC 2026 schedule](https://files.dtcc.com/download/assets/23036-25/9fd437c6cea411f0b57c0aec4933d5f6#page=1) · [NSCC 2027 schedule](https://files.dtcc.com/download/assets/a9854/78ba7964dc7e11f1aaaf3a4dd749b5ad#page=1) · [NYSE hours](https://www.nyse.com/trade/hours-calendars) · [FINRA delivery rule](https://www.finra.org/rules-guidance/rulebooks/finra-rules/11320)

The original PDFs were retained and checked from the private
`settlement-publications-v1/2026-12-04` archive. The Columbus Day and
Veterans Day notice SHA-256 hashes are, respectively,
`57ca3eefc504793166264a717275758636ca14cfaf065487f58aeefe81ac7286`
and `51e21917b3bc795d539896eff97ae0c9d0c0ee75fec9dc98500a088465d40fce`.

## Trading and settlement on the approved dates

The December 5 UTC audit queried Alpaca's read-only v2 and v3 paper
calendars for the exact approved exploration and validation dates.
Both endpoints matched the local XNYS core open and close for all
417 sessions, including five shortened sessions. Each endpoint
returned the same settlement date for every trade date. Settlement
agreed with the next XNYS session on 412 dates. All five exceptions
fell in exploration. [Alpaca v2 calendar](https://docs.alpaca.markets/us/reference/legacycalendar) · [Alpaca v3 calendar](https://docs.alpaca.markets/us/reference/calendar-2)

| Trade date | Next NYSE session | Settlement date | Published evidence |
| --- | --- | --- | --- |
| October 11, 2024 | October 14 | October 15 | [NSCC Columbus Day 2024](https://www.dtcc.com/-/media/Files/pdf/2024/9/11/a9492.pdf#page=1) |
| November 8, 2024 | November 11 | November 12 | [NSCC Veterans Day 2024](https://www.dtcc.com/-/media/Files/pdf/2024/10/11/a9503.pdf#page=1) |
| January 8, 2025 | January 10 | January 9 | [Nasdaq day-of-mourning notice](https://classic.nasdaqtrader.com/TraderNews.aspx?id=ECA2024-632) |
| October 10, 2025 | October 13 | October 14 | [NSCC Columbus Day 2025](https://www.dtcc.com/-/media/Files/pdf/2025/9/3/a9637.pdf#page=1) |
| November 10, 2025 | November 11 | November 12 | [NSCC Veterans Day 2025](https://www.dtcc.com/-/media/Files/pdf/2025/10/2/a9648.pdf#page=1) |

The notice lookup now includes the four holiday-session trade dates
paired with their preceding trade dates, plus January 8. All nine
dated trade-to-settlement pairs match both broker calendars. A
synthetic January 8 sale remained pending that day and released cash on
January 9, when clearing was open and NYSE trading was closed. On the
four preceding-to-bank-holiday trade dates, the shared replay ledger's
next-session rule would schedule settlement one calendar day early.
The audit checks calendar dates and synthetic cash availability.
Account credit times and any impact on the frozen replay remain
unmeasured. [Shared replay ledger](../../src/buddycore/ledger.py) · [Settlement lookup tests](../../tests/test_settlement_calendar.py)

The latest Alpaca calendar receipt arrived at
`2026-12-05T03:44:36.566723Z`. The private
`approved-market-calendar-v1/report.json` has SHA-256
`0c305dca4487a62fbe2ad37351836340adb87a7ffd6424f99215dff5ff673e51`.

```sh
uv run --no-sync python scripts/audit_approved_market_calendar.py
```

## Published dates in the synthetic order journal

The journal can initialize from a published settlement date. It looks
up the New York trading date at the opening instruction's UTC
`available_at` and stores the date, notice availability time and source
URL in the journal's hashed fixture. Missing or late evidence prevents
journal creation. Recovery uses the stored date to rebuild the pending
sale credit from persisted fills. The timeline includes the stored
notice for new published-settlement journals.
[Synthetic order journal](../../src/tradingbuddy/research/synthetic_order_journal.py)

The reopened journal recovered notice-backed credits due July 3 for a
synthetic July 1, 2019 sale, October 15 for an October 11, 2024 sale, and
January 9 for a January 8, 2025 sale. Each credit appeared when its fill
became visible. Repeating the fill left a single credit. The saved
notice and timeline digest agreed after removing the date from the
lookup table. A separate check rejected a stored notice whose time was
one microsecond after the decision, even after recomputing the payload
checksum. A previously saved timeline without notice metadata exported
the same bytes. Broker cash release times remain unobserved.
[Journal replay tests](../../tests/test_synthetic_order_journal.py)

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

The account returned by restart reconciliation now carries its
confirmation requirement through date advances, fill postings and
serialization. A same-date advance previously promoted a pending
$100 credit and allowed a one-share entry. The restart drill now keeps
the entry at zero shares after a date advance. A carried credit can
still clear on that same date when a complete snapshot confirms the
release. The sizing check approved one share at the receipt time.
Legacy account records use the existing calendar-based replay policy.
[Cash account implementation](../../src/buddycore/confirmed_cash.py) · [Restart drill](../../tests/test_synthetic_order_journal.py)

## Settlement on the 2019 monthly SPY grid

The regular-way standard in 2019 was T+2. The SEC's T+1 change took effect
for covered trades on May 28, 2024. A next-session assumption would release
cash too early on the twelve 2019 monthly SPY dates. The synthetic allocation
rehearsal can require a notice available by the decision instead.
[SEC T+2 rule](https://www.sec.gov/files/rules/final/2017/34-80295.pdf#page=1) · [SEC T+1 compliance guide](https://www.sec.gov/investment/settlement-cycle-small-entity-compliance-guide-15c6-1-15c6-2-204-2) · [Published settlement in the SPY rehearsal](2026-12-04-spy-allocation-rehearsal.md#published-sale-settlement-dates)

Both Alpaca paper calendar endpoints returned all 252 NYSE core sessions
in 2019, matched their trading hours, and agreed on all 252 settlement
dates. The dates agreed with 14 FINRA pairs checked around Independence
Day, Columbus Day, and Veterans Day. On four dates, counting two exchange
sessions leads the paper settlement date by one day. FINRA confirms each
later date. [Alpaca v2 calendar](https://docs.alpaca.markets/us/reference/legacycalendar-1) · [Alpaca v3 calendar](https://docs.alpaca.markets/us/reference/calendar-2) · [FINRA July dates](https://www.finra.org/sites/default/files/notice_doc_file_ref/Information-Notice-122118.pdf#page=2) · [FINRA bank holidays](https://www.finra.org/sites/default/files/notice_doc_file_ref/Information-Notice-122118.pdf#page=3)

On all twelve fixed SPY openings, the two calendar endpoints place
regular-way settlement on the second following exchange session and
before the next monthly opening. For the July 1 sale date, FINRA also
explicitly shows July 3. A synthetic sale using that notice left the
proceeds pending on July 2 and released them on July 3 in the day-level
cash ledger. The API receipts were acquired on December 5, 2026 UTC.
They provide a retrospective date check. Actual broker release times and
interest treatment while a sale is pending remain unverified.
[Cash ledger test](../../tests/test_settlement_calendar.py)

```bash
uv run --no-sync python scripts/audit_spy_historical_settlement.py
shasum -a 256 data/quarantine/spy-historical-settlement-v1/coverage.json
```

The offline report validates the archived response bytes, preserves both
source hashes, and leaves a missing or disagreeing date unresolved. Its
SHA-256 is `fb1efb13ae58ba03abd225805e4b998b45e96a1812e89a7a26e9c9834f5eb749`.

## What the Alpaca paper account exposes

On December 4 the read-only check retrieved the pinned Alpaca paper
account twice, at 08:29:39.978 and 08:29:40.308 UTC. Both reads showed
an active, flat account with no order or fill history. The check also
recorded which balance fields were present and whether their numeric
values agreed between reads. The receipt omits account identifiers and
balance amounts. [Read-only check](../../scripts/check_paper_account_readiness.py)

| Field | Observed in both paper responses | Documented use |
| --- | --- | --- |
| `cash` | Numeric and stable | Account cash balance |
| `buying_power` | Numeric and stable | Trading capacity; equals `cash` in the 1× classification |
| `non_marginable_buying_power` | Numeric and stable | Capacity for assets such as crypto; Alpaca says security-sale proceeds reach this field after settlement |
| `multiplier` | Numeric and stable | Buying-power classification |
| `settled_cash` | Absent | No direct field in either observed response |
| `cash_withdrawable`, `cash_transferable` | Absent | Alpaca's Broker API FAQ describes these fields as updating after stock settlement |

The individual Trading API documentation distinguishes cash from the
buying-power classification. Alpaca says its direct securities accounts
are margin accounts and that limited-margin accounts can trade with
unsettled funds. Its separate Broker API FAQ distinguishes the cash
balance update at execution from later updates to withdrawal and
transfer amounts. [Trading account fields](https://docs.alpaca.markets/us/docs/account-plans),
[Cash-account support](https://alpaca.markets/support/alpaca-cash-accounts),
[Non-marginable buying power](https://alpaca.markets/support/why-do-i-get-an-error-of-insufficient-balance-when-my-cash-balance-holds-the-requested-amount),
[Broker API settlement FAQ](https://docs.alpaca.markets/us/v1.1/docs/broker-api-faq#why-is-there-no-cash_withdrawable-and-cash_transferable-increase-after-selling-a-stock)

The account activity schema identifies `FILL` as an execution record
and timestamps that execution. The redacted receipt establishes which
fields this pinned paper account exposed while flat. Settlement evidence
remains unverified until an authoritative account observation ties a
cash release to an actual sale. The preflight reports that gate separately.
[Trading API activity schema](https://docs.alpaca.markets/us/docs/account-activities)
