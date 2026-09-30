# Lesson 4 — Building financial software people can audit

**Fintech** means software applied to money or financial services. A polished
screen is not enough: a financial system must be able to explain what it knew,
what it did, and whether its records agree with reality.

## Preserve a trace of each step

Imagine a future simulated decision. A reviewer should be able to follow:

```mermaid
flowchart LR
    A[Source data] --> B[Time and quality checks]
    B --> C[Proposed decision]
    C --> D[Risk check]
    D --> E[Simulated order or rejection]
    E --> F[Account record]
```

Each arrow needs a timestamp and an identifier. A **contract** is a defined
record shape: required fields, allowed values, and validation rules. A
**checksum** is a fingerprint of bytes; it helps detect a changed snapshot.
**Provenance** means knowing where an item came from, when it was retrieved,
and which version of it was used.

TradingBuddy already stores original Alpaca responses and normalized copies
with manifests and checksums. The original response is preserved because a
later parser correction should not rewrite history. The program should explain
an incomplete collection, not quietly treat it as complete.

## Make repeated actions safe

Networks fail and jobs restart. **Idempotency** means repeating the same request
does not accidentally create a second financial action. In a future broker
phase, an order would need a stable client ID so a retry does not become a
duplicate buy. There is no broker-order code path enabled now.

**Reconciliation** means comparing two records that should agree. For example,
a future internal account ledger would compare its cash, positions, and fills
with the broker's records. A mismatch is an operational problem to investigate,
not a number to silently force into balance.

## Put checks between an idea and an action

A model or strategy may propose something unreasonable. A separate **risk
engine** checks hard limits such as allowed symbol, cash, size, and duplicate
order state. A failure should produce an explicit rejection and trace. Future
trading permission is a distinct decision; a valid proposal alone must never
submit an order.

Other essential controls include:

- **Least privilege:** a data-reading process should not have order-submission
  powers.
- **Secret handling:** credentials stay in local environment variables or a
  secret store, never source control or logs.
- **Observability:** record stale data, failed jobs, and processing delay.
- **Versioning:** pin data, code, and configuration so a result can be repeated.
- **Tests with fakes:** test failure cases without contacting a real broker.

## Why the shared core exists

`buddycore` contains contracts and a replay clock that both products can use.
`tradingbuddy` contains intraday-specific collection and, later, trading
research. FinanceBuddy can import the shared core, but the core must not depend
on TradingBuddy. That boundary makes the common definitions testable and avoids
silently importing intraday assumptions into longer-horizon work.

## Read the actual system

- [Shared event contracts](../src/buddycore/contracts.py): look for fields like
  `event_time`, `available_at`, and `session_date` before reading the code.
- [Replay clock](../src/buddycore/clock.py): find the check that hides a bar
  until it is complete.
- [Historical collection](../src/tradingbuddy/data/collect.py): scan the names
  `entitlement_probe`, `collect`, and `propose_splits`; no need to understand
  every line.
- [FinanceBuddy plan](../FinanceBuddy_Implementation_Plan.md): see the source,
  Researcher, Investor, and risk components as future design, not finished
  features.
- [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces): later source for company filing data. Learn why filing timestamps and source identity matter before using the API.

**Check yourself:** If a request times out after a broker accepted an order,
why is blindly sending a new order dangerous? If a vendor revises a historical
file, what information would you need to reproduce an old research result?
Then read [Lesson 5](05-building-the-buddies.md).
