# Sector rehearsal with partial fills and cancellations

The previous rehearsal applied each arm as a batch. This fixture replays
individual simulated events after the same eleven-symbol quote gate. It
uses fictional symbols and explicit fills, so the exercise isolates order
state and cash from any model or market return. [Atomic carry rehearsal](2026-12-03-sector-rebalance-rehearsal.md)

## Fixture rules

Begin from the prior session's immutable wallet. An externally supplied
synthetic activation may open one whole-share limit instruction per symbol.
Buy instructions wait until all planned sales are terminal. Each open buy
reserves the cost of the unfilled shares at its limit, with zero fees in
this fixture. Fill records decrement the outstanding quantity and debit
settled cash at their actual synthetic prices. Sale proceeds remain
pending until the next exchange session. A cancellation releases only
the unfilled quantity and any corresponding reserve. A cash-denied
activation is terminal for that scheduled decision.

Process records that are visible by the specified replay clock. Replaying
the same original wallet and event log reconstructs the same state.
Identical records are idempotent. Conflicting IDs, excess fills and new
fills after a terminal event require reconciliation. Preserve the
verified prefix for that reconciliation. This is an offline replay
fixture with no connection to market or broker endpoints.

## Verified outcomes

| Checkpoint | Result |
|---|---|
| Sale of three A shares, one fills at $25 | Four A shares remained. Cancelling the open two kept the single fill and its $25 pending credit. |
| Replacement purchase required $60 against $40 settled | The simulated activation was denied despite the pending $25. On the next exchange session, the sale credit brought settled cash to $65. |
| Three-share B buy at a $30 limit, with $100 settled | The open order reserved $90. When one share filled at $29, settled cash was $71 and the two remaining shares reserved $60. A competing $25 buy was denied. |
| B remainder cancelled | The $60 reserve was released. The one filled B share remained and settled cash stayed at $71. |

Replaying serialized events reproduced the same holdings, fills and cash
reservations. A fill that became visible after a checkpoint was absent
from that checkpoint. An exact duplicate sale was posted once.
Conflicting IDs, overfills, and a new fill after cancellation failed
verification. A missing quote in the shared gate blocked all execution
evidence while still settling already-due cash.

```sh
uv run pytest tests/test_sector_rebalance.py
```

The rehearsal covers deterministic accounting for provided synthetic
events. Broker acknowledgment, network interruption, order identity
reconciliation and live execution quality require their own evidence.
