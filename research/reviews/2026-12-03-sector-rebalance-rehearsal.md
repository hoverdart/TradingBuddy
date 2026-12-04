# Carrying sector positions through a skipped rebalance

The 2019 coverage audit missed at least two months at every tested quote
cutoff. This rehearsal tests a shared skip rule before any market strategy
evaluation. It uses eleven fictional symbols A through K, fixed whole-share
instructions for three arms, and synthetic quote and fill observations.
The arms stand in for the candidate and two controls. The fixture assigns
their instructions directly. It computes no rankings or performance.
[2019 coverage audit](2026-12-03-sector-monthly-coverage.md)

## Rehearsal contract

Settle already-due cash credits at the exchange session boundary even when
the next rebalance is blocked. The shared quote check runs only on each
month's first XNYS session and requires all eleven market observations.
Use the latest event among observations actually available by the cutoff.
A missing, stale, future, crossed, zero-depth or conflicting observation
blocks the batch for every arm. The age limit is the existing two-second
rehearsal limit. A later arrival leaves the original decision unchanged.
No delayed rebalance is attempted on a later session of the same month.

For an eligible batch, apply the explicit synthetic fills only after the
decision. Advance each sale's cash proceeds to the next exchange session
using the T+1 convention from the cash-account plan. A buy can use only
cash that was already settled before the synthetic fills. Reject an
unaffordable arm's entire hypothetical batch and report the denial. Atomic
application is a fixture assumption. A real portfolio would need policy
for partial fills and a separately specified way to size or stage the
rebalance. [TradingBuddy cash-account policy](../../TradingBuddy_Implementation_Plan.md#4-non-negotiable-risk-and-execution-behavior) · [SEC settlement bulletin](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/new-t1-settlement-cycle-what-investors-need-know-investor-bulletin)

## Verified outcomes

| Synthetic checkpoint | Result |
|---|---|
| June 1, stale quote for K | All three arms carried their shares and made zero fills. Credits due June 1 still settled. The ranked arm's existing cash advanced from $25 to $30. |
| June 1, replacement quote arrives one microsecond after the cutoff | Replaying from the same pre-session balances produced the same result and zero fills. |
| June 2, all eleven quotes fresh | The session was unscheduled for rebalancing. Credits due June 2 settled and holdings carried. The ranked and equal-weight arms had $40 and $90 of settled cash. |
| July 1, all eleven quotes fresh | The ranked arm's proposed $62 buy exceeded its $40 settled balance. The whole synthetic batch was denied, leaving both its holdings and cash intact. The equal-weight arm completed its sale and buy, with $28 settled and $24 pending. The frozen control's $31 buy used its existing settled cash. |
| July 2 | The equal-weight arm's $24 sale credit settled, bringing its cash to $52 with holdings carried. |

The three tests also checked simultaneous conflicting events, a newer
zero-depth quote, a fill at the decision timestamp, and Friday-to-Monday
settlement. The existing replay fill simulator supplies the later observed
bid or ask and enforces displayed depth. Its single-position cash rules are
reused against one shared balance, with separate whole-share holdings in
the rehearsal. Replaying the original inputs reproduces the result.
Reapplying the decision to its own post-session balances is rejected.

```sh
uv run pytest tests/test_sector_rebalance.py
```

The fixture establishes that an observation can block rebalancing without
blocking settlement. Sizing and the timing of effective cash release in
a future venue or account still require independent evidence.
