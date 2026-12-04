# Synthetic SPY distribution and spendable-cash rehearsal

December 4, 2026. This rehearsal projects one ordinary whole-share cash
distribution from an immutable preceding-close holding, the issuer's
dated terms, and one full broker credit receipt. All three inputs have
availability timestamps. The entitlement follows the shares held before
the ex-date. The issuer's payable date and the receipt of spendable cash
are separate events. [Investor.gov ex-dividend guidance](https://www.investor.gov/introduction-investing/investing-basics/glossary/ex-dividend-dates-when-are-you-entitled-stock-and)

The earlier four-ETF model releases receivables by payable date and
makes sale proceeds available within the same rebalance. Those are
properties of its frozen implementation. The SPY rehearsal keeps sale
settlement in the existing cash-account ledger and requires the payment
receipt to match the entitlement terms before it contributes spendable
funds. The real SPY study still needs broker credit records and a
settlement convention appropriate to its dates. The U.S. standard moved
from T+2 to T+1 on May 28, 2024 for most covered transactions.
[Frozen four-ETF model](../../src/tradingbuddy/research/monthly.py) · [SEC settlement bulletin](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/new-t1-settlement-cycle-what-investors-need-know-investor-bulletin)

## Rehearsal results

Four synthetic shares held at the December 5 close earned a $5
distribution after the December 6 ex-date began. The same four shares
sold on the ex-date, producing a separate $80 credit due on December 10.
The distribution was payable December 9, and its matching receipt became
visible at 9:36 a.m. Eastern that day.

| Synthetic checkpoint | Spendable cash | Distribution receivable | Unsettled sale proceeds |
| --- | ---: | ---: | ---: |
| December 9 opening diagnostic at 9:32 a.m. | $20 | $5 | $80 |
| December 9 at the matching receipt | $25 | $0 | $80 |
| December 10 settlement, after the synthetic $25 purchase | $80 | $0 | $0 |

The existing cash account denied a $25 purchase before the receipt and
accepted it afterward. The sale proceeds remained pending until their
separate settlement date. In a second case, an issuer correction
reconciled an initially unmatched payment and made it available at the
correction's receipt time. A further correction raised a reconciliation
status while preserving the already matched credit. Conflicting notices
at the same timestamp and a holding from the wrong session were rejected.

The planned SPY comparison needs these same cash constraints in both
arms. Pending entitlements or pending sale proceeds cannot support a buy
merely because the assets appear in account equity. This module records
an immutable matched credit with its receipt ID for use by a later
ledger integration. Broker rounding, withholding, due bills, multiple
payments for one entitlement, and discretionary allocation rules remain
outside this standard cash-distribution fixture.

```bash
uv run pytest tests/test_distribution_rehearsal.py tests/test_sector_rebalance.py tests/test_minute_replay_protocol.py
```
