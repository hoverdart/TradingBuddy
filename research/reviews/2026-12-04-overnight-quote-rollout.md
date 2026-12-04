# Overnight quote coverage before the December 6 rollout

Alpaca's rollout notice places consolidated overnight exchange data
from 9:00 p.m. to 4:00 a.m. Eastern beginning December 6. The 8:00 to
9:00 p.m. exchange pause is a separate hour when ATSs can still operate.
FINRA describes the reported trade date as starting at 8:00 p.m.
Eastern, so a Sunday overnight event can belong to Monday's trade date.
Alpaca lists consolidated SIP and overnight ATS as separate feeds.
[Alpaca rollout](https://docs.alpaca.markets/us/docs/nms-exchanges-235-overnight-dec-6-2026-faq) · [FINRA extended-hours guidance](https://syndication.finra.org/content/extended-hours-trading-know-facts-0)

TradingBuddy stores event timestamps in UTC and derives each row's
`session_date` from the event's New York civil date. It checks regular
session membership against the published exchange open and close. The
fixture kept a Sunday 9:00 p.m. event on Sunday's civil date, even
though UTC was already Monday. Only the 9:30 a.m. Monday event counted
toward regular-session coverage. Historical quotes still lack their
original receipt times.
[Snapshot normalization](../../src/tradingbuddy/data/snapshots.py) · [Boundary tests](../../tests/test_overnight_quote_rollout.py)

## Reference captured before launch

The prelaunch reference is Sunday, November 29, and the launch check
uses Sunday, December 6. Each historical request covers the minute
before and the minute after 9:00 p.m. Eastern. A separate SIP request
uses the first regular open the following morning, with the same
one-minute boundaries. SIP and Blue Ocean ATS each have their own
overnight request and archived responses.
[Alpaca historical quote endpoint](https://docs.alpaca.markets/us/reference/stockquotes-1)

| Reference window and feed | SPY updates before | SPY updates after | XLF updates before | XLF updates after |
| --- | ---: | ---: | ---: | ---: |
| Sunday 9:00 p.m. Eastern, SIP | 0 | 0 | 0 | 0 |
| Sunday 9:00 p.m. Eastern, Blue Ocean ATS | 3,036 | 3,665 | 2 | 0 |
| Monday 9:30 a.m. Eastern, SIP | 5,150 | 34,977 | 271 | 5,870 |

Each overnight request returned one page and completed successfully.
The Monday SIP window returned five pages. Only the updates after the
specified Monday opening boundary were counted in regular-session
coverage. These counts summarize quote messages in the sampled windows.

The reference report reproduced from the original archived pages. Its
SHA-256 is
`bcf01305fb43583fd8975c41c6391b854a56061be40efbc53d968dae9c2415e0`.
The launch check is scheduled for December 7 at 9:48 a.m. Eastern, two
minutes after the latest window clears the historical feed delay. Live
overnight receipt timing and launch-window coverage remain unverified.

```sh
uv run --no-sync python scripts/audit_overnight_quote_rollout.py reference
```

[Quote coverage audit](../../scripts/audit_overnight_quote_rollout.py)
